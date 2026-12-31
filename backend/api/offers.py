"""Offer 管理 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.offer import *
from backend.schemas.common import PageResult
from backend.services.offer_service import (
    create_offer, update_offer, set_offer_status, get_offer, list_offers,
    get_salary_advice,
)

router = APIRouter()


@router.post("", response_model=OfferOut, status_code=201, summary="创建Offer")
async def create(
    body: OfferCreate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("offer:write")),
):
    return await create_offer(db, body, user_id=current_user.id, ip=request.client.host)


@router.get("", response_model=PageResult[OfferOut], summary="Offer列表")
async def list_(
    page: int = 1, page_size: int = 20,
    application_id: int | None = None,
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("offer:read")),
):
    from backend.security.rbac import get_user_data_scope
    scope = await get_user_data_scope(db, current_user.id)
    q = OfferListQuery(page=page, page_size=page_size,
                        application_id=application_id, status=status)
    return await list_offers(db, q, user_id=current_user.id,
                              is_superuser=current_user.is_superuser, data_scope=scope)


@router.get("/{offer_id}", response_model=OfferOut, summary="Offer详情")
async def get(
    offer_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("offer:read")),
):
    return await get_offer(db, offer_id)


@router.put("/{offer_id}", response_model=OfferOut, summary="更新Offer")
async def update(
    offer_id: int, body: OfferUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("offer:write")),
):
    return await update_offer(db, offer_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/{offer_id}/status", response_model=OfferStatusSetResult, summary="设置Offer状态")
async def status_(
    offer_id: int, body: OfferStatusSetRequest, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("offer:write")),
):
    return await set_offer_status(db, offer_id, body, user_id=current_user.id, ip=request.client.host)


@router.post("/salary-advice", response_model=SalaryAdviceResult, summary="薪资建议")
async def salary_advice(
    body: SalaryAdviceRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("offer:read")),
):
    return await get_salary_advice(db, body)