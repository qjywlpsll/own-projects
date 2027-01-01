"""下载 ORION 本地语音输入（ASR）所需模型到 models/voice/（免费、无需云账号，约 300MB）。

模型与来源（都可用环境变量 HF_ENDPOINT 替换成其它 hf 镜像）：
  - SenseVoice int8（中英日韩粤离线识别，sherpa-onnx 版，2025-09-09）
  - CT-Transformer 中文标点（int8，sherpa-onnx 社区镜像）
  - Silero VAD（sherpa-onnx 官方发布）

用法（在项目根目录）：
  .\\.venv\\Scripts\\python.exe scripts\\fetch_voice_models.py           # 下载缺失的文件
  .\\.venv\\Scripts\\python.exe scripts\\fetch_voice_models.py --status  # 只检查是否齐全
  .\\.venv\\Scripts\\python.exe scripts\\fetch_voice_models.py --force   # 重新下载
下载位置默认 models/voice/（可用环境变量 ORION_VOICE_MODEL_DIR 改），已加入 .gitignore，不会进仓库。
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)  # type: ignore[attr-defined]
except Exception:  # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = Path(os.environ.get("ORION_VOICE_MODEL_DIR", str(ROOT / "models" / "voice")))
HF = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com").rstrip("/")

FILES: list[tuple[str, list[str], int, str]] = [
    (
        "silero_vad.onnx",
        [
            f"{HF}/R4kSo1997/sherpa-onnx-silero-vad-v5/resolve/main/silero_vad.onnx",
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
        ],
        600_000,
        "Silero VAD（语音活动检测）",
    ),
    (
        "sensevoice/model.int8.onnx",
        [f"{HF}/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/resolve/main/model.int8.onnx"],
        200_000_000,
        "SenseVoice int8（语音识别）",
    ),
    (
        "sensevoice/tokens.txt",
        [f"{HF}/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09/resolve/main/tokens.txt"],
        100_000,
        "SenseVoice 词表",
    ),
    (
        "punct/model.int8.onnx",
        [
            f"{HF}/ranger810/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12-int8/resolve/main/model.int8.onnx",
            f"{HF}/csukuangfj/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12/resolve/main/model.onnx",
        ],
        60_000_000,
        "中文标点模型（CT-Transformer int8）",
    ),
]


def _human(n: float) -> str:
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


def download_any(urls: list[str], dest: Path, min_size: int, label: str) -> None:
    errors = []
    for i, url in enumerate(urls):
        try:
            download(url, dest, min_size, label)
            return
        except SystemExit:
            errors.append(url)
            if i + 1 < len(urls):
                print("  换下一个来源重试…")
    print("✗ 所有来源都下载失败。可尝试：设置环境变量 HF_ENDPOINT 换镜像；或检查网络/代理后重试。")
    raise SystemExit(1)


def download(url: str, dest: Path, min_size: int, label: str) -> None:
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    t0 = time.time()
    last = t0
    done = 0
    print(f"→ 下载 {label}：{dest.relative_to(MODEL_DIR)}")
    try:
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(connect=30, read=180, write=30, pool=30)) as client:
            with client.stream("GET", url, headers={"User-Agent": "orion-voice-setup"}) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length") or 0)
                with open(tmp, "wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        now = time.time()
                        if now - last >= 2:
                            last = now
                            pct = (f"{done / total * 100:.0f}%" if total else f"{_human(done)}")
                            print(f"    {_human(done)} / {_human(total) if total else '?'}  ({pct})  {now - t0:.0f}s")
    except Exception as e:  # noqa: BLE001
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:  # noqa: BLE001
            pass
        print(f"✗ 来源失败（{url.split('/')[2]}）：{type(e).__name__}: {str(e)[:120]}")
        raise SystemExit(1)
    if done < min_size:
        try:
            tmp.unlink()
        except Exception:  # noqa: BLE001
            pass
        print(f"✗ 文件大小异常（{_human(done)}，期望 ≥ {_human(min_size)}），已删除。")
        raise SystemExit(1)
    tmp.replace(dest)
    print(f"✓ {dest.relative_to(MODEL_DIR)}  {_human(done)}  {time.time() - t0:.1f}s")


def main() -> int:
    ap = argparse.ArgumentParser(description="下载 ORION 本地语音输入模型")
    ap.add_argument("--status", action="store_true", help="只检查模型是否齐全")
    ap.add_argument("--force", action="store_true", help="强制重新下载")
    args = ap.parse_args()

    print(f"模型目录：{MODEL_DIR}")
    missing = []
    for rel, urls, min_size, label in FILES:
        dest = MODEL_DIR / rel
        ok = dest.exists() and dest.stat().st_size >= min_size
        print(f"  [{'OK' if ok else '缺失'}] {rel}  ({label})" + (f"  {_human(dest.stat().st_size)}" if ok else ""))
        if not ok:
            missing.append((rel, urls, min_size, label))
    if args.status or not missing:
        if not missing:
            print("✓ 语音模型已齐全（语音输入可用）")
            return 0
        print("✗ 还有模型未下载；运行本脚本（不加参数）下载。")
        return 0 if args.status else 1
    for rel, urls, min_size, label in missing:
        download_any(urls, MODEL_DIR / rel, min_size, label)
    print("✓ 全部完成。重启 ORION 服务后，在 AI 主控台点麦克风按钮即可使用。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
