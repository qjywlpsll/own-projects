"""审计日志"""
from sqlalchemy.ext.asyncio import AsyncSession
from backend.db.models import AuditLog


async def write_audit(
    db: AsyncSession,
    user_id: int | None,
    action: str,
    resource_type: str,
    resource_id: int | None = None,
    detail: dict | None = None,
    ip: str | None = None,
    actor_type: str = "human",
):
    log = AuditLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        detail=detail,
        ip=ip,
        actor_type=actor_type,
    )
    db.add(log)
    await db.flush()
