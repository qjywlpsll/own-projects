"""FastAPI 依赖注入"""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from backend.db.session import get_db
from backend.db.models import User
from backend.security.session import get_user_by_token
from backend.security.rbac import get_user_permissions, check_permission


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """从 Authorization header 提取当前用户"""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "未登录")
    token = auth[7:]
    user = await get_user_by_token(db, token)
    if not user:
        raise HTTPException(401, "会话过期，请重新登录")
    request.state.current_user = user
    request.state.token = token
    return user


def require_perm(perm_code: str):
    """权限检查依赖工厂"""
    async def checker(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
        perms = await get_user_permissions(db, user.id)
        if not check_permission(perms, perm_code, user.is_superuser):
            raise HTTPException(403, f"无权限: {perm_code}")
        return user
    return checker
