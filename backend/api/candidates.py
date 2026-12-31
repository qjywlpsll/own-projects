"""候选人管理 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, File, UploadFile, Form, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.candidate import *
from backend.schemas.common import PageResult
from backend.services.candidate_service import (
    create_candidate, update_candidate, get_candidate, get_candidate_detail,
    list_candidates, delete_candidate, upload_resume, auto_tag, record_view,
    get_candidate_stats,
)

router = APIRouter()


@router.post("", response_model=CandidateOut, status_code=201, summary="创建候选人")
async def create(
    body: CandidateCreate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:write")),
):
    return await create_candidate(db, body, user_id=current_user.id, ip=request.client.host)


@router.get("", response_model=PageResult[CandidateOut], summary="候选人列表")
async def list_(
    page: int = 1, page_size: int = 20,
    isolation_client_id: int | None = None,
    status: str | None = None,
    city: str | None = None,
    education: str | None = None,
    min_years: int | None = None,
    max_years: int | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    source_channel: str | None = None,
    current_company: str | None = None,
    tag_key: str | None = None,
    tag_value: str | None = None,
    only_mine: bool = False,
    has_resume: bool | None = None,
    exclude_purchased: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:read")),
):
    from backend.security.rbac import get_user_data_scope
    scope = await get_user_data_scope(db, current_user.id)
    q = CandidateListQuery(
        page=page, page_size=page_size, isolation_client_id=isolation_client_id,
        status=status, city=city, education=education, min_years=min_years,
        max_years=max_years, salary_min=salary_min, salary_max=salary_max,
        source_channel=source_channel, current_company=current_company,
        tag_key=tag_key, tag_value=tag_value, only_mine=only_mine,
        has_resume=has_resume, exclude_purchased=exclude_purchased,
    )
    return await list_candidates(db, q, user_id=current_user.id,
                                  is_superuser=current_user.is_superuser, data_scope=scope)


@router.get("/{candidate_id}", response_model=CandidateOut, summary="候选人详情")
async def get(
    candidate_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:read")),
):
    return await get_candidate(db, candidate_id)


@router.get("/{candidate_id}/detail", response_model=CandidateDetail, summary="候选人完整详情")
async def detail(
    candidate_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:read")),
):
    return await get_candidate_detail(db, candidate_id)


@router.put("/{candidate_id}", response_model=CandidateOut, summary="更新候选人")
async def update(
    candidate_id: int, body: CandidateUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:write")),
):
    return await update_candidate(db, candidate_id, body, user_id=current_user.id, ip=request.client.host)


@router.delete("/{candidate_id}", summary="删除候选人")
async def delete(
    candidate_id: int, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:write")),
):
    await delete_candidate(db, candidate_id, user_id=current_user.id, ip=request.client.host)
    return {"message": f"候选人 #{candidate_id} 已删除"}


@router.post("/upload-resume", response_model=ResumeUploadResult, summary="上传简历")
async def upload(
    file: UploadFile = File(...),
    candidate_id: int | None = Form(None),
    purchased_by_client_id: int | None = Form(None),
    source_channel: str | None = Form(None),
    name: str | None = Form(None),
    auto_tag_: bool = Form(True),
    index_vectors: bool = Form(True),
    use_ai: bool = Form(True),
    strict_dedup: bool = Form(False),
    request: Request = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:write")),
):
    content = await file.read()
    options = ResumeUploadOptions(
        candidate_id=candidate_id, purchased_by_client_id=purchased_by_client_id,
        source_channel=source_channel, name=name, auto_tag=auto_tag_,
        index_vectors=index_vectors, use_ai=use_ai, strict_dedup=strict_dedup,
    )
    return await upload_resume(db, content, file.filename or "unknown",
                                file.content_type or "application/octet-stream",
                                options, user_id=current_user.id, ip=request.client.host if request else None)


@router.post("/auto-tag", response_model=AutoTagResult, summary="自动打标签")
async def auto_tag_(
    body: AutoTagRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:write")),
):
    return await auto_tag(db, body)


@router.post("/record-view", response_model=ResumeViewOut, status_code=201, summary="记录简历查看")
async def view_record(
    body: ResumeViewCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:read")),
):
    return await record_view(db, body, user_id=current_user.id)


@router.get("/stats/summary", response_model=CandidateStats, summary="人才库仪表盘")
async def stats(
    isolation_client_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("candidate:read")),
):
    return await get_candidate_stats(db, isolation_client_id)