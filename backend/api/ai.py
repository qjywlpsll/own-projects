"""AI 主控台 API：对话 / 每日首次早报 / 会话历史"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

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
