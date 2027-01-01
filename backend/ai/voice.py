"""ORION 本地实时语音输入（ASR）+ 可选播报的语音会话底座。

设计：
- 浏览器麦克风 → AudioWorklet（16k / mono / s16le / 20ms 帧）→ WebSocket 二进制帧
- 本模块每个连接一个 Silero VAD：自动判断「开始说话 / 说完」
- 说完的语音段用本地 sherpa-onnx SenseVoice int8 识别（中英日韩粤）+ CT-Transformer 标点
- 纯 CPU 可跑：不需要云账号、API Key、按分钟计费；数据不出本机

模型文件不随仓库分发：放在 models/voice/（.gitignore），用 scripts/fetch_voice_models.py 下载。
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
VOICE_TICKET_TTL = 120  # 一次性 WebSocket 票据有效期（秒）


def _model_root() -> Path:
    env = os.environ.get("ORION_VOICE_MODEL_DIR", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "models" / "voice"


def _paths() -> dict[str, Path]:
    root = _model_root()
    return {
        "silero_vad": root / "silero_vad.onnx",
        "sv_model": root / "sensevoice" / "model.int8.onnx",
        "sv_tokens": root / "sensevoice" / "tokens.txt",
        "punct": root / "punct" / "model.int8.onnx",
    }


def voice_available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return all(p.exists() for p in _paths().values())


def voice_info() -> dict[str, Any]:
    p = _paths()
    installed = True
    try:
        import sherpa_onnx  # noqa: F401
    except Exception:  # noqa: BLE001
        installed = False
    return {
        "available": voice_available(),
        "installed": installed,
        "engine": "sherpa-onnx · SenseVoice int8 + Silero VAD + CT-Transformer 标点",
        "local_only": True,
        "sample_rate": SAMPLE_RATE,
        "model_dir": str(_model_root()),
        "missing": [k for k, v in p.items() if not v.exists()],
    }


# ── 懒加载模型（线程安全；模型加载约 2s，首次使用/重启后第一次说话稍等） ──────────
_lock = threading.Lock()
_recognizer = None
_punctuation = None


def load_models() -> None:
    global _recognizer, _punctuation
    if _recognizer is not None:
        return
    with _lock:
        if _recognizer is not None:
            return
        import sherpa_onnx

        p = _paths()
        t0 = time.time()
        rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(p["sv_model"]), tokens=str(p["sv_tokens"]),
            num_threads=4, use_itn=True, language="auto", debug=False,
        )
        pcfg = sherpa_onnx.OfflinePunctuationConfig()
        pcfg.model.ct_transformer = str(p["punct"])
        pcfg.model.num_threads = 2
        pcfg.model.provider = "cpu"
        pun = sherpa_onnx.OfflinePunctuation(pcfg)
        _punctuation = pun
        _recognizer = rec
        logger.info("voice: local ASR models loaded in %.2fs", time.time() - t0)


def _new_vad():
    import sherpa_onnx

    cfg = sherpa_onnx.VadModelConfig()
    cfg.silero_vad.model = str(_paths()["silero_vad"])
    cfg.silero_vad.threshold = 0.5
    cfg.silero_vad.min_silence_duration = 0.65
    cfg.silero_vad.min_speech_duration = 0.25
    cfg.silero_vad.max_speech_duration = 25.0
    cfg.sample_rate = SAMPLE_RATE
    cfg.num_threads = 1
    cfg.provider = "cpu"
    return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=60)


def _recognize(samples: np.ndarray) -> str:
    load_models()
    st = _recognizer.create_stream()
    st.accept_waveform(SAMPLE_RATE, samples)
    _recognizer.decode_stream(st)
    raw = (st.result.text or "").strip()
    if not raw:
        return ""
    if _punctuation is not None:
        try:
            raw = _punctuation.add_punctuation(raw).strip()
        except Exception:  # noqa: BLE001
            logger.exception("voice: punctuation failed")
    return raw


class VoiceStreamSession:
    """单个语音 WebSocket 连接的 VAD + 识别状态（一个连接内顺序处理）。"""

    def __init__(self) -> None:
        load_models()
        self.vad = _new_vad()
        self.window = int(getattr(self.vad.config.silero_vad, "window_size", 512) or 512)
        self._pending = np.zeros(0, dtype=np.float32)
        self._in_speech = False

    def reset(self) -> None:
        try:
            self.vad.reset()
        except Exception:  # noqa: BLE001
            pass
        self._pending = np.zeros(0, dtype=np.float32)
        self._in_speech = False

    def _emit_segment(self, arr: np.ndarray, events: list[dict]) -> None:
        self._in_speech = False
        events.append({"type": "speech_ended"})
        if arr.size < int(0.2 * SAMPLE_RATE):
            return
        try:
            text = _recognize(arr)
        except Exception as e:  # noqa: BLE001
            logger.exception("voice: ASR failed")
            events.append({"type": "error", "error": f"识别失败：{type(e).__name__}"})
            return
        core = text.strip("，。？！、,.?! 　")
        if core:
            events.append({"type": "asr_final", "text": text, "duration": round(float(arr.size) / SAMPLE_RATE, 2)})

    def feed_pcm16(self, data: bytes) -> list[dict]:
        """接收 16k / mono / s16le 的 PCM 字节，返回事件：
        speech_started / speech_ended / asr_final{text,duration} / error。
        """
        events: list[dict] = []
        if not data:
            return events
        if len(data) % 2:
            data = data[:-1]
        samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        self._pending = np.concatenate([self._pending, samples]) if self._pending.size else samples
        while self._pending.size >= self.window:
            win = self._pending[: self.window]
            self._pending = self._pending[self.window:]
            self.vad.accept_waveform(win)
            now = bool(self.vad.is_speech_detected())
            if now and not self._in_speech:
                self._in_speech = True
                events.append({"type": "speech_started"})
            while not self.vad.empty():
                seg = self.vad.front
                arr = np.array(seg.samples, dtype=np.float32)
                self.vad.pop()
                self._emit_segment(arr, events)
            if (not now) and self._in_speech and self.vad.empty():
                self._in_speech = False
        return events


# ── 一次性 WebSocket 票据（内存，单进程；HTTP 鉴权拿票 → WS 用票，避免 token 进 URL 日志） ──
_tickets: dict[str, tuple[int, float]] = {}
_tickets_lock = threading.Lock()


def create_voice_ticket(user_id: int) -> str:
    now = time.time()
    with _tickets_lock:
        for k in [k for k, (_, exp) in _tickets.items() if exp < now]:
            _tickets.pop(k, None)
        ticket = secrets.token_urlsafe(24)
        _tickets[ticket] = (int(user_id), now + VOICE_TICKET_TTL)
    return ticket


def consume_voice_ticket(ticket: str) -> int | None:
    if not ticket:
        return None
    with _tickets_lock:
        item = _tickets.pop(ticket, None)
    if not item:
        return None
    user_id, exp = item
    if exp < time.time():
        return None
    return user_id
