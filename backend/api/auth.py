"""认证 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User
from backend.schemas.auth import *
from backend.schemas.common import PageResult
from backend.security.password import hash_password, verify_password
from backend.security.session import create_session, revoke_session

router = APIRouter()


@router.post("/login", response_model=LoginResponse, summary="登录")
async def login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select
    stmt = select(User).where(User.username == body.username, User.is_active == True)
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "用户名或密码错误")

    token = await create_session(db, user, ip=request.client.host or "", ua=request.headers.get("User-Agent", ""))

    from backend.security.rbac import get_user_permissions, get_user_data_scope
    perms = await get_user_permissions(db, user.id)
    scope = await get_user_data_scope(db, user.id)

    return LoginResponse(
        access_token=token,
        expires_in=86400,
        user=UserOut(
            id=user.id, username=user.username, display_name=user.display_name or "",
            phone=user.phone, email=user.email, is_active=user.is_active,
            is_superuser=user.is_superuser, roles=[], permissions=sorted(perms),
            data_scope=scope,
            created_at=user.created_at, updated_at=user.updated_at,
        ),
    )


@router.post("/logout", summary="登出")
async def logout(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    token = request.state.token
    await revoke_session(db, token)
    return {"message": "已登出"}


@router.get("/me", response_model=UserOut, summary="当前用户信息")
async def me(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from backend.security.rbac import get_user_permissions, get_user_data_scope
    perms = await get_user_permissions(db, current_user.id)
    scope = await get_user_data_scope(db, current_user.id)
    return UserOut(
        id=current_user.id, username=current_user.username,
        display_name=current_user.display_name or "",
        phone=current_user.phone, email=current_user.email,
        is_active=current_user.is_active, is_superuser=current_user.is_superuser,
        roles=[], permissions=sorted(perms),
        data_scope="all" if current_user.is_superuser else scope,
        created_at=current_user.created_at, updated_at=current_user.updated_at,
    )


@router.post("/change-password", summary="修改密码")
async def change_password(
    body: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not verify_password(body.old_password, current_user.password_hash):
        raise HTTPException(400, "原密码错误")
    current_user.password_hash = hash_password(body.new_password)
    await db.flush()
    return {"message": "密码已修改"}


# ── 用户管理（admin only）──
@router.get("/users", response_model=PageResult[UserOut], summary="用户列表")
async def list_users(
    page: int = 1, page_size: int = 20,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_perm("admin:user")),
):
    from sqlalchemy import func, select
    q = UserListQuery(page=page, page_size=page_size)
    stmt = select(User).offset(q.offset).limit(q.limit)
    cnt = (await db.execute(select(func.count(User.id)))).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [UserOut(
        id=u.id, username=u.username, display_name=u.display_name or "",
        phone=u.phone, email=u.email, is_active=u.is_active,
        is_superuser=u.is_superuser, roles=[], permissions=[],
        data_scope="all" if u.is_superuser else "self",
        created_at=u.created_at, updated_at=u.updated_at,
    ) for u in rows]
    return PageResult.build(outs, cnt, page, page_size)


@router.post("/users", response_model=UserOut, status_code=201, summary="创建用户")
async def create_user(
    body: UserCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_perm("admin:user")),
):
    from sqlalchemy import select
    existing = (await db.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, f"用户名 {body.username} 已存在")
    user = User(
        username=body.username, password_hash=hash_password(body.password),
        display_name=body.display_name or "", phone=body.phone, email=body.email,
        is_active=body.is_active, is_superuser=body.is_superuser,
    )
    db.add(user)
    await db.flush()
    return UserOut(
        id=user.id, username=user.username, display_name=user.display_name or "",
        phone=user.phone, email=user.email, is_active=user.is_active,
        is_superuser=user.is_superuser, roles=body.roles, permissions=[],
        data_scope="all" if user.is_superuser else "self",
        created_at=user.created_at, updated_at=user.updated_at,
    )


@router.put("/users/{user_id}", response_model=UserOut, summary="更新用户")
async def update_user(
    user_id: int, body: UserUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_perm("admin:user")),
):
    from sqlalchemy import select
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user:
        raise HTTPException(404, f"用户 #{user_id} 不存在")
    for k in ("display_name", "phone", "email", "is_active", "is_superuser"):
        v = getattr(body, k, None)
        if v is not None:
            setattr(user, k, v)
    if body.password:
        user.password_hash = hash_password(body.password)
    await db.flush()
    return UserOut(
        id=user.id, username=user.username, display_name=user.display_name or "",
        phone=user.phone, email=user.email, is_active=user.is_active,
        is_superuser=user.is_superuser, roles=[], permissions=[],
        data_scope="all" if user.is_superuser else "self",
        created_at=user.created_at, updated_at=user.updated_at,
    )
