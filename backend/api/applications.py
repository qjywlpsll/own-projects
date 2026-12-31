"""推荐流程 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.application import *
from backend.schemas.common import PageResult
from backend.services.application_service import (
    create_application, advance_stage, update_status, set_priority,
    update_application, record_event, get_application, get_application_detail,
    list_applications, get_board, get_timeline, get_stage_machine, ai_match_application,
)

router = APIRouter()


@router.post("", response_model=ApplicationOut, status_code=201, summary="创建推荐流程")
async def create(
    body: ApplicationCreate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:write")),
):
    return await create_application(db, body, user_id=current_user.id, ip=request.client.host)


@router.get("", response_model=PageResult[ApplicationOut], summary="推荐列表")
async def list_(
    page: int = 1, page_size: int = 20,
    stage: str | None = None,
    status: str | None = None,
    priority: int | None = None,
    job_id: int | None = None,
    candidate_id: int | None = None,
    only_mine: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:read")),
):
    from backend.security.rbac import get_user_data_scope
    scope = await get_user_data_scope(db, current_user.id)
    q = ApplicationListQuery(page=page, page_size=page_size, stage=stage,
                              status=status, priority=priority, job_id=job_id,
                              candidate_id=candidate_id, only_mine=only_mine)
    return await list_applications(db, q, user_id=current_user.id,
                                    is_superuser=current_user.is_superuser, data_scope=scope)


@router.get("/board", response_model=ApplicationBoardOut, summary="流程看板")
async def board(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:read")),
):
    return await get_board(db, user_id=current_user.id)


@router.get("/stage-machine", response_model=StageMachineOut, summary="状态机定义")
async def stage_machine(
    current_user: User = Depends(require_perm("application:read")),
):
    return get_stage_machine()


@router.get("/{application_id}", response_model=ApplicationOut, summary="推荐详情")
async def get(
    application_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:read")),
):
    return await get_application(db, application_id)


@router.get("/{application_id}/detail", response_model=ApplicationDetail, summary="推荐完整详情")
async def detail(
    application_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:read")),
):
    return await get_application_detail(db, application_id)


@router.get("/{application_id}/timeline", response_model=list[ApplicationTimelineItem], summary="事件时间线")
async def timeline(
    application_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:read")),
):
    return await get_timeline(db, application_id)


@router.put("/{application_id}", response_model=ApplicationOut, summary="更新推荐")
async def update(
    application_id: int, body: ApplicationUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:write")),
):
    return await update_application(db, application_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/{application_id}/advance", response_model=StageAdvanceResult, summary="阶段推进")
async def advance(
    application_id: int, body: StageAdvanceRequest, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:write")),
):
    return await advance_stage(db, application_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/{application_id}/status", response_model=ApplicationOut, summary="更新状态")
async def status_(
    application_id: int, body: ApplicationStatusUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:write")),
):
    return await update_status(db, application_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/{application_id}/priority", response_model=ApplicationOut, summary="设置优先级")
async def priority_(
    application_id: int, body: ApplicationPriorityUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:write")),
):
    return await set_priority(db, application_id, body, user_id=current_user.id)


@router.post("/{application_id}/ai-match", response_model=ApplicationOut, summary="AI 人岗匹配打分")
async def ai_match(
    application_id: int, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:write")),
):
    return await ai_match_application(db, application_id, user_id=current_user.id, ip=request.client.host)


@router.post("/{application_id}/events", response_model=ApplicationEventOut, status_code=201, summary="记录事件")
async def events(
    application_id: int, body: ApplicationEventCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("application:write")),
):
    return await record_event(db, application_id, body, user_id=current_user.id)
