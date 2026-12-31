"""待办 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.todo import *
from backend.services.todo_service import (
    generate_weekly_todos, reprioritize, dismiss_todo, get_todo_stats,
)

router = APIRouter()


@router.get("/weekly", response_model=WeeklyTodos, summary="本周待办")
async def weekly(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await generate_weekly_todos(db)


@router.post("/reprioritize", response_model=ReprioritizeResult, summary="重新排序")
async def reprioritize_(
    body: ReprioritizeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await reprioritize(db, body)


@router.post("/dismiss", summary="标记已办")
async def dismiss(
    body: DismissTodoRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ok = await dismiss_todo(db, body, user_id=current_user.id)
    return {"ok": ok, "todo_id": body.todo_id}


@router.get("/stats", response_model=TodoStats, summary="待办统计")
async def stats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_todo_stats(db)