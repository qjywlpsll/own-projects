"""AI 主控台 API：对话 / 每日首次早报 / 会话历史 / 本地语音输入（ASR）"""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.ai.voice import (
    VOICE_TICKET_TTL,
    VoiceStreamSession,
    consume_voice_ticket,
    create_voice_ticket,
    load_models,
    voice_available,
    voice_info,
)
from backend.ai.master_agent import (
    get_conversation_detail,
    get_daily_greeting,
    list_conversations,
    run_master_chat,
)
from backend.api.deps import get_current_user
from backend.db.models import User
from backend.db.session import get_db

router = APIRouter()
logger = logging.getLogger(__name__)
voicelog = logging.getLogger("uvicorn.error")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    conversation_id: int | None = Field(None, description="空 = 新开一个对话")


@router.post("/chat", summary="和主控 AI 对话（自动派活给底座 AI）")
async def chat(
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await run_master_chat(db, current_user.id, body.message, body.conversation_id)


@router.get("/greeting", summary="当天首次打开星图页时的主动早报")
async def greeting(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_daily_greeting(db, current_user)


@router.get("/conversations", summary="我的对话列表")
async def conversations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return {"items": await list_conversations(db, current_user.id)}


@router.get("/conversations/{conversation_id}", summary="单个对话的完整消息")
async def conversation(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    d = await get_conversation_detail(db, current_user.id, conversation_id)
    if not d:
        raise HTTPException(404, "对话不存在")
    return d


# ═══════════════════════════════════════════════════════════
#  本地语音输入（ASR）：sherpa-onnx · 免云账号 · 数据不出本机
# ═══════════════════════════════════════════════════════════
class VoiceTicketOut(BaseModel):
    ticket: str = Field(..., description="一次性 WebSocket 票据，120 秒内有效")
    expires_in: int
    engine: str = "local-sherpa"


@router.get("/voice/status", summary="语音输入能力状态（本地模型是否就绪）")
async def voice_status(current_user: User = Depends(get_current_user)):
    return voice_info()


@router.post("/voice/ticket", response_model=VoiceTicketOut, summary="获取一次性语音 WebSocket 票据")
async def voice_ticket(current_user: User = Depends(get_current_user)):
    if not voice_available():
        raise HTTPException(
            503,
            "语音引擎未就绪：请先在项目目录运行 scripts/fetch_voice_models.py 下载本地模型（免费）",
        )
    return VoiceTicketOut(ticket=create_voice_ticket(current_user.id), expires_in=VOICE_TICKET_TTL)


@router.websocket("/voice/ws")
async def voice_ws(websocket: WebSocket, ticket: str = ""):
    """浏览器 ↔ 后端语音通道。
    - 上行：二进制帧 = 16k/mono/s16le PCM；文本帧 = JSON 控制（mute / unmute / end / ping）
    - 下行：JSON 事件（ready / state / speech_started / speech_ended / asr_final / error）
    """
    await websocket.accept()
    user_id = consume_voice_ticket(ticket)
    if user_id is None:
        await websocket.send_json({"type": "error", "error": "语音会话凭据无效或已过期，请重新点击语音"})
        try:
            await websocket.close(code=4401)
        except Exception:  # noqa: BLE001
            pass
        return
    if not voice_available():
        await websocket.send_json({"type": "error", "error": "语音引擎未就绪：本地模型缺失，请先运行 scripts/fetch_voice_models.py"})
        try:
            await websocket.close(code=1011)
        except Exception:  # noqa: BLE001
            pass
        return
    await websocket.send_json({"type": "state", "state": "loading", "text": "正在加载本地语音引擎…"})
    try:
        await asyncio.to_thread(load_models)
        session = await asyncio.to_thread(VoiceStreamSession)
    except Exception as e:  # noqa: BLE001
        logger.exception("voice: init failed")
        await websocket.send_json({"type": "error", "error": f"语音引擎启动失败：{type(e).__name__}: {str(e)[:120]}"})
        try:
            await websocket.close(code=1011)
        except Exception:  # noqa: BLE001
            pass
        return
    await websocket.send_json({"type": "ready", "engine": "local-sherpa", "user_id": user_id})
    frames_in = 0
    bytes_in = 0
    asr_count = 0
    first_audio_logged = False
    voicelog.info("voice: ws open user=%s", user_id)
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            audio = msg.get("bytes")
            if audio:
                frames_in += 1
                bytes_in += len(audio)
                if not first_audio_logged:
                    first_audio_logged = True
                    voicelog.info("voice: first audio frame user=%s bytes=%d", user_id, len(audio))
                events = await asyncio.to_thread(session.feed_pcm16, audio)
                for ev in events:
                    etype = ev.get("type")
                    if etype == "speech_started":
                        voicelog.info("voice: speech_started user=%s", user_id)
                    elif etype == "asr_final":
                        asr_count += 1
                        voicelog.info("voice: asr_final user=%s text=%r", user_id, str(ev.get("text", ""))[:80])
                    await websocket.send_json(ev)
                continue
            text = msg.get("text")
            if not text:
                continue
            try:
                data = json.loads(text)
            except Exception:  # noqa: BLE001
                continue
            mtype = data.get("type")
            if mtype == "end":
                break
            if mtype == "mute":
                await asyncio.to_thread(session.reset)
                await websocket.send_json({"type": "state", "state": "muted"})
            elif mtype == "unmute":
                await asyncio.to_thread(session.reset)
                await websocket.send_json({"type": "state", "state": "listening"})
            elif mtype == "reset":
                # 前端开始/结束 TTS 播报时清空服务端 VAD 缓冲（播报期间前端不上行音频，避免回声自触发）
                await asyncio.to_thread(session.reset)
            elif mtype == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        logger.exception("voice: ws error")
    finally:
        voicelog.info("voice: ws closed user=%s frames=%d bytes=%d asr=%d", user_id, frames_in, bytes_in, asr_count)
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass
