"""会话管理"""
import secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from backend.db.models import LoginSession, User
from backend.config import settings


async def create_session(db: AsyncSession, user: User, ip: str = "", ua: str = "") -> str:
    token = secrets.token_urlsafe(48)
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours)
    session = LoginSession(user_id=user.id, token=token, expires_at=expires, ip=ip, user_agent=ua)
    db.add(session)
    await db.flush()
    return token


async def get_user_by_token(db: AsyncSession, token: str) -> User | None:
    stmt = select(LoginSession).where(
        LoginSession.token == token,
        LoginSession.is_revoked == False,
        LoginSession.expires_at > datetime.now(timezone.utc),
    )
    result = await db.execute(stmt)
    ls = result.scalar_one_or_none()
    if not ls:
        return None
    stmt2 = select(User).where(User.id == ls.user_id, User.is_active == True)
    result2 = await db.execute(stmt2)
    return result2.scalar_one_or_none()


async def revoke_session(db: AsyncSession, token: str):
    await db.execute(
        update(LoginSession).where(LoginSession.token == token).values(is_revoked=True)
    )
