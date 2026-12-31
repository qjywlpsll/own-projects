"""记忆存取 API"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Request, Query
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.services.memory_service import (
    write_atom,
    query_by_entity,
    query_by_context,
    query_for_ai_task,
    aggregate_client_profile,
    aggregate_job_profile,
    aggregate_candidate_tags,
    aggregate_channel_effectiveness,
    aggregate_salary_ranges,
)
from backend.infra.exceptions import NotFoundError

router = APIRouter()


# ── Request / Response Schemas ──

class WriteAtomRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: str = Field(..., min_length=1, max_length=32, description="client/job/candidate/application")
    entity_id: int = Field(..., ge=0)
    atom_type: str = Field(default="event", max_length=32, description="action/decision/insight/correction/event/observation")
    content: str = Field(..., min_length=1, max_length=5000)
    structured_data: dict | None = None
    tag_level: str = Field(default="event", max_length=16)
    source: str = Field(default="ai", max_length=16)
    related_application_id: int | None = None
    related_job_id: int | None = None
    related_client_id: int | None = None
    is_confirmed: bool = False
    expires_at: datetime | None = None


class AtomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: int | None = None
    atom_type: str
    content: str
    tag_level: str
    source: str
    is_confirmed: bool
    created_at: datetime | None = None
    expires_at: datetime | None = None
    structured_data: dict | None = None
    related_application_id: int | None = None
    related_job_id: int | None = None
    related_client_id: int | None = None


class AtomListResponse(BaseModel):
    items: list[AtomOut]
    total: int


class AIQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_type: str = Field(..., description="client_briefing/jd_parse/match_scoring/salary_advice/risk_assessment/review_report")
    entity_ids: dict[str, list[int]] = Field(default_factory=dict)
    token_budget: int = Field(default=25000, ge=1000, le=100000)


# ── Endpoints ──


@router.post("/atoms", response_model=AtomOut, status_code=201, summary="写入记忆原子")
async def create_atom(
    body: WriteAtomRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """写入一条记忆原子。每次 AI 动作 / 人工决策 / 底座状态变更都应调用。"""
    await require_perm("memory:write")(current_user, db)

    atom = await write_atom(
        db=db,
        entity_type=body.entity_type,
        entity_id=body.entity_id,
        atom_type=body.atom_type,
        content=body.content,
        structured_data=body.structured_data,
        tag_level=body.tag_level,
        source=body.source,
        source_actor_id=current_user.id,
        related_application_id=body.related_application_id,
        related_job_id=body.related_job_id,
        related_client_id=body.related_client_id,
        is_confirmed=body.is_confirmed,
        expires_at=body.expires_at,
        user_id=current_user.id,
        ip=request.client.host if request.client else None,
    )
    return AtomOut.model_validate(atom)


@router.get("/atoms/entity/{entity_type}/{entity_id}", response_model=AtomListResponse, summary="按实体查询记忆")
async def list_atoms_by_entity(
    entity_type: str,
    entity_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tag_level: str | None = Query(default=None, description="long_term/event/insight/correction"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """按实体类型+ID 分页查询记忆原子列表。"""
    await require_perm("memory:read")(current_user, db)

    tag_levels = [tag_level] if tag_level else None
    atoms, total = await query_by_entity(
        db, entity_type=entity_type, entity_id=entity_id,
        limit=limit, offset=offset, tag_levels=tag_levels,
    )
    return AtomListResponse(
        items=[AtomOut.model_validate(a) for a in atoms],
        total=total,
    )


@router.get("/atoms/context", response_model=AtomListResponse, summary="多条件上下文检索")
async def list_atoms_by_context(
    entity_type: str | None = Query(default=None),
    entity_id: int | None = Query(default=None),
    related_application_id: int | None = Query(default=None),
    related_job_id: int | None = Query(default=None),
    related_client_id: int | None = Query(default=None),
    tag_level: str | None = Query(default=None),
    keyword: str | None = Query(default=None, description="按内容关键字模糊过滤"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """多条件上下文检索（OR 关系）。至少传一个条件。"""
    await require_perm("memory:read")(current_user, db)

    tag_levels = [tag_level] if tag_level else None
    atoms, total = await query_by_context(
        db,
        entity_type=entity_type,
        entity_id=entity_id,
        related_application_id=related_application_id,
        related_job_id=related_job_id,
        related_client_id=related_client_id,
        tag_levels=tag_levels,
        keyword=keyword,
        limit=limit, offset=offset,
    )
    return AtomListResponse(
        items=[AtomOut.model_validate(a) for a in atoms],
        total=total,
    )


@router.post("/atoms/ai-query", response_model=AtomListResponse, summary="为AI任务检索记忆（Token预算）")
async def ai_query(
    body: AIQueryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """按场景为 AI 任务组装上下文，控制 token 预算。"""
    await require_perm("memory:read")(current_user, db)

    atoms = await query_for_ai_task(
        db,
        task_type=body.task_type,
        entity_ids=body.entity_ids,
        token_budget=body.token_budget,
    )
    return AtomListResponse(
        items=[AtomOut.model_validate(a) for a in atoms],
        total=len(atoms),
    )


# ── 五个数据底座视图 ──


@router.get("/views/client/{client_id}", summary="客户画像聚合视图")
async def view_client_profile(
    client_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_perm("memory:read")(current_user, db)
    return await aggregate_client_profile(db, client_id)


@router.get("/views/job/{job_id}", summary="岗位画像聚合视图")
async def view_job_profile(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_perm("memory:read")(current_user, db)
    return await aggregate_job_profile(db, job_id)


@router.get("/views/candidate/{candidate_id}", summary="候选人标签聚合视图")
async def view_candidate_tags(
    candidate_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_perm("memory:read")(current_user, db)
    return await aggregate_candidate_tags(db, candidate_id)


@router.get("/views/channels", summary="渠道效果聚合视图")
async def view_channels(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_perm("memory:read")(current_user, db)
    return {"channels": await aggregate_channel_effectiveness(db)}


@router.get("/views/salary", summary="薪资成交区间聚合视图")
async def view_salary(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await require_perm("memory:read")(current_user, db)
    return {"salary_ranges": await aggregate_salary_ranges(db)}
