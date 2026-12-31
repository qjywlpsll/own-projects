"""岗位管理 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.job import *
from backend.schemas.common import PageResult
from backend.services.job_service import (
    create_job, update_job, update_job_status, get_job, get_job_detail,
    list_jobs, delete_job, parse_jd, save_parse_result,
)

router = APIRouter()


@router.post("", response_model=JobOut, status_code=201, summary="创建岗位")
async def create(
    body: JobCreate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:write")),
):
    return await create_job(db, body, user_id=current_user.id, ip=request.client.host)


@router.get("", response_model=PageResult[JobOut], summary="岗位列表")
async def list_(
    page: int = 1, page_size: int = 20,
    client_id: int | None = None,
    status: str | None = None,
    city: str | None = None,
    department: str | None = None,
    only_mine: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:read")),
):
    from backend.security.rbac import get_user_data_scope
    scope = await get_user_data_scope(db, current_user.id)
    q = JobListQuery(page=page, page_size=page_size, client_id=client_id,
                     status=status, city=city, department=department, only_mine=only_mine)
    return await list_jobs(db, q, user_id=current_user.id,
                            is_superuser=current_user.is_superuser, data_scope=scope)


@router.get("/{job_id}", response_model=JobOut, summary="岗位详情")
async def get(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:read")),
):
    return await get_job(db, job_id)


@router.get("/{job_id}/detail", response_model=JobDetail, summary="岗位完整详情")
async def detail(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:read")),
):
    return await get_job_detail(db, job_id)


@router.put("/{job_id}", response_model=JobOut, summary="更新岗位")
async def update(
    job_id: int, body: JobUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:write")),
):
    return await update_job(db, job_id, body, user_id=current_user.id, ip=request.client.host)


@router.put("/{job_id}/status", response_model=JobOut, summary="更新岗位状态")
async def status_(
    job_id: int, body: JobStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:write")),
):
    return await update_job_status(db, job_id, body, user_id=current_user.id)


@router.delete("/{job_id}", summary="删除岗位")
async def delete(
    job_id: int, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:write")),
):
    await delete_job(db, job_id, user_id=current_user.id, ip=request.client.host)
    return {"message": f"岗位 #{job_id} 已删除"}


@router.post("/parse-jd", response_model=JDParseResult, summary="JD拆解解析")
async def parse_jd_(
    body: JDParseRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:write")),
):
    result = await parse_jd(db, body)
    if body.persist and body.job_id:
        try:
            await save_parse_result(
                db,
                JDSaveRequest(job_id=body.job_id, parsed=result,
                              overwrite_requirements=True, update_profile=True,
                              index_vectors=False),
                user_id=current_user.id,
            )
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] parse-jd persist failed: {e}")
    return result


@router.post("/save-parse", response_model=JobDetail, summary="保存JD拆解结果")
async def save_parse(
    body: JDSaveRequest, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("job:write")),
):
    return await save_parse_result(db, body, user_id=current_user.id)
