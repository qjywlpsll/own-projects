"""面试管理 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.interview import *
from backend.schemas.common import PageResult
from backend.services.interview_service import (
    create_interview, update_interview, submit_feedback, get_interview,
    list_interviews, generate_outline,
)

router = APIRouter()


@router.post("", response_model=InterviewOut, status_code=201, summary="创建面试")
async def create(
    body: InterviewCreate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("interview:write")),
):
    return await create_interview(db, body, user_id=current_user.id, ip=request.client.host)


@router.get("", response_model=PageResult[InterviewOut], summary="面试列表")
async def list_(
    page: int = 1, page_size: int = 20,
    application_id: int | None = None,
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("interview:read")),
):
    from backend.security.rbac import get_user_data_scope
    scope = await get_user_data_scope(db, current_user.id)
    q = InterviewListQuery(page=page, page_size=page_size,
                            application_id=application_id, status=status)
    return await list_interviews(db, q, user_id=current_user.id,
                                  is_superuser=current_user.is_superuser, data_scope=scope)


@router.get("/{interview_id}", response_model=InterviewOut, summary="面试详情")
async def get(
    interview_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("interview:read")),
):
    return await get_interview(db, interview_id)


@router.put("/{interview_id}", response_model=InterviewOut, summary="更新面试")
async def update(
    interview_id: int, body: InterviewUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("interview:write")),
):
    return await update_interview(db, interview_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/{interview_id}/feedback", response_model=FeedbackSubmitResult, summary="提交面试反馈")
async def feedback(
    interview_id: int, body: FeedbackSubmitRequest, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("interview:write")),
):
    return await submit_feedback(db, interview_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/outline", response_model=InterviewOutlineResult, summary="生成面试提纲")
async def outline(
    body: InterviewOutlineRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("interview:write")),
):
    return await generate_outline(db, body)