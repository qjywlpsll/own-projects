"""复盘报告 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.report import *
from backend.schemas.common import PageResult
from backend.services.report_service import (
    generate_report, get_dashboard, get_flywheel, list_reports,
)

router = APIRouter()


@router.post("/generate", response_model=ReportOut, summary="生成报告")
async def generate(
    body: ReportGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("report:read")),
):
    return await generate_report(db, body, user_id=current_user.id)


@router.get("/dashboard", response_model=DashboardSnapshot, summary="仪表盘")
async def dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("report:read")),
):
    return await get_dashboard(db, user_id=current_user.id)


from pydantic import BaseModel


class MasterBriefRequest(BaseModel):
    use_ai: bool = True
    write_memory: bool = False


@router.get("/master-brief", summary="主控AI早报（GET）")
async def master_brief_get(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from backend.ai.master import build_master_brief
    return await build_master_brief(db, current_user.id, use_ai=True, write_memory=False)


@router.post("/master-brief", summary="主控AI早报（生成并可选写记忆）")
async def master_brief_post(
    body: MasterBriefRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from backend.ai.master import build_master_brief
    use_ai = body.use_ai if body else True
    write_memory = body.write_memory if body else True
    return await build_master_brief(db, current_user.id, use_ai=use_ai, write_memory=write_memory)


@router.get("/flywheel", response_model=DataFlywheelView, summary="数据飞轮视图")
async def flywheel(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("report:read")),
):
    return await get_flywheel(db)


@router.get("", response_model=PageResult[ReportOut], summary="报告列表")
async def list_(
    page: int = 1, page_size: int = 20,
    report_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("report:read")),
):
    q = ReportListQuery(page=page, page_size=page_size, report_type=report_type)
    return await list_reports(db, q, user_id=current_user.id)
