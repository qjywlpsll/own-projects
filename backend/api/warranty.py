"""质保管理 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.warranty import *
from backend.schemas.common import PageResult
from backend.services.warranty_service import (
    create_warranty, update_warranty, update_checkpoint, mark_risk,
    get_warranty, list_warranties, get_stats,
)

router = APIRouter()


@router.post("", response_model=WarrantyOut, status_code=201, summary="创建质保")
async def create(
    body: WarrantyCreate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("warranty:write")),
):
    return await create_warranty(db, body, user_id=current_user.id, ip=request.client.host)


@router.get("", response_model=PageResult[WarrantyOut], summary="质保列表")
async def list_(
    page: int = 1, page_size: int = 20,
    application_id: int | None = None,
    client_id: int | None = None,
    status: str | None = None,
    risk_level: str | None = None,
    final_payment_status: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("warranty:read")),
):
    from backend.security.rbac import get_user_data_scope
    scope = await get_user_data_scope(db, current_user.id)
    q = WarrantyListQuery(page=page, page_size=page_size, application_id=application_id,
                           client_id=client_id, status=status, risk_level=risk_level,
                           final_payment_status=final_payment_status)
    return await list_warranties(db, q, user_id=current_user.id,
                                  is_superuser=current_user.is_superuser, data_scope=scope)


@router.get("/stats", response_model=WarrantyStats, summary="质保仪表盘")
async def stats(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("warranty:read")),
):
    return await get_stats(db)


@router.get("/{warranty_id}", response_model=WarrantyOut, summary="质保详情")
async def get(
    warranty_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("warranty:read")),
):
    return await get_warranty(db, warranty_id)


@router.put("/{warranty_id}", response_model=WarrantyOut, summary="更新质保")
async def update(
    warranty_id: int, body: WarrantyUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("warranty:write")),
):
    return await update_warranty(db, warranty_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/checkpoint", response_model=WarrantyOut, summary="更新回访节点")
async def checkpoint(
    body: CheckpointUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("warranty:write")),
):
    return await update_checkpoint(db, body, user_id=current_user.id)


@router.post("/{warranty_id}/mark-risk", response_model=WarrantyOut, summary="标记风险")
async def risk(
    warranty_id: int, body: RiskSignalInput,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("warranty:write")),
):
    return await mark_risk(db, warranty_id, body, user_id=current_user.id)