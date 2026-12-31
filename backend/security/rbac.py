"""RBAC 权限检查"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from backend.db.models import User, UserRole, Role, Permission


async def get_user_permissions(db: AsyncSession, user_id: int) -> set[str]:
    stmt = (
        select(Permission.code)
        .select_from(Permission)
        .join(Role.permissions)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
    )
    result = await db.execute(stmt)
    return {row[0] for row in result.fetchall()}


async def get_user_data_scope(db: AsyncSession, user_id: int) -> str:
    stmt = (
        select(Role.data_scope)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
    )
    result = await db.execute(stmt)
    scopes = [row[0] for row in result.fetchall()]
    if "all" in scopes:
        return "all"
    if "team" in scopes:
        return "team"
    return "self"


def check_permission(user_perms: set[str], required: str, is_superuser: bool = False) -> bool:
    if is_superuser:
        return True
    return required in user_perms
