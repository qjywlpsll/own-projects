"""客户管理 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.client import *
from backend.schemas.common import PageResult
from backend.services.client_service import (
    create_client, update_client, get_client, get_client_detail,
    list_clients, delete_client, check_duplicate, generate_profile, get_briefing,
)
from backend.security.rbac import get_user_permissions, get_user_data_scope

router = APIRouter()


@router.post("", response_model=ClientOut, status_code=201, summary="创建客户")
async def create(
    body: ClientCreate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:write")),
):
    return await create_client(db, body, user_id=current_user.id, ip=request.client.host)


@router.get("", response_model=PageResult[ClientOut], summary="客户列表")
async def list_(
    page: int = 1, page_size: int = 20,
    status: str | None = None,
    industry: str | None = None,
    city: str | None = None,
    only_mine: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:read")),
):
    scope = await get_user_data_scope(db, current_user.id)
    q = ClientListQuery(page=page, page_size=page_size, status=status,
                        industry=industry, city=city, only_mine=only_mine)
    return await list_clients(db, q, user_id=current_user.id,
                               is_superuser=current_user.is_superuser, data_scope=scope)


@router.get("/{client_id}", response_model=ClientOut, summary="客户详情")
async def get(
    client_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:read")),
):
    return await get_client(db, client_id)


@router.get("/{client_id}/detail", response_model=ClientDetail, summary="客户完整详情")
async def detail(
    client_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:read")),
):
    return await get_client_detail(db, client_id)


@router.put("/{client_id}", response_model=ClientOut, summary="更新客户")
async def update(
    client_id: int, body: ClientUpdate, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:write")),
):
    return await update_client(db, client_id, body, user_id=current_user.id, ip=request.client.host)


@router.delete("/{client_id}", summary="删除客户")
async def delete(
    client_id: int, request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:write")),
):
    await delete_client(db, client_id, user_id=current_user.id, ip=request.client.host)
    return {"message": f"客户 #{client_id} 已删除"}


@router.post("/check-duplicate", response_model=ClientDuplicateResult, summary="客户查重")
async def dup_check(
    body: ClientDuplicateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:read")),
):
    return await check_duplicate(db, body)


@router.post("/{client_id}/profile", response_model=ClientProfileResult, summary="生成客户画像")
async def profile(
    client_id: int, body: ClientProfileRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:read")),
):
    return await generate_profile(db, client_id, body)


@router.get("/{client_id}/briefing", response_model=ClientBriefing, summary="客户简报")
async def briefing(
    client_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("client:read")),
):
    return await get_briefing(db, client_id)