"""管理后台 API"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.session import get_db
from backend.api.deps import get_current_user, require_perm
from backend.db.models import User, AuditLog, Client, Job, Candidate, Application, Interview, Offer, Warranty
from backend.schemas.auth import *
from backend.schemas.common import PageResult

router = APIRouter()


@router.get("/audit-logs", response_model=PageResult[AuditLogOut], summary="审计日志")
async def audit_logs(
    page: int = 1, page_size: int = 50,
    user_id: int | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("admin:audit")),
):
    q = AuditQuery(page=page, page_size=page_size, user_id=user_id,
                   action=action, resource_type=resource_type)
    stmt = select(AuditLog)
    if q.user_id:
        stmt = stmt.where(AuditLog.user_id == q.user_id)
    if q.action:
        stmt = stmt.where(AuditLog.action == q.action)
    if q.resource_type:
        stmt = stmt.where(AuditLog.resource_type == q.resource_type)
    cnt_stmt = select(func.count(AuditLog.id))
    for clause in stmt.whereclause.operands if hasattr(stmt.whereclause, 'operands') else [stmt.whereclause]:
        if clause is not None and not isinstance(clause, bool):
            cnt_stmt = cnt_stmt.where(clause)
    stmt = stmt.order_by(AuditLog.created_at.desc()).offset(q.offset).limit(q.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [AuditLogOut(
        id=a.id, user_id=a.user_id, action=a.action, resource_type=a.resource_type,
        resource_id=a.resource_id, detail=a.detail, ip=a.ip, actor_type=a.actor_type,
        created_at=a.created_at,
    ) for a in rows]
    return PageResult.build(outs, total, page, page_size)


@router.get("/system-status", response_model=SystemStatus, summary="系统状态")
async def system_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_perm("admin:audit")),
):
    from datetime import datetime, timezone

    # count all tables
    counts: dict[str, int] = {}
    stmt_counts: list[tuple[str, Any]] = [
        ("users", User), ("clients", Client), ("jobs", Job),
        ("candidates", Candidate), ("applications", Application),
        ("interviews", Interview), ("offers", Offer), ("warranties", Warranty),
        ("audit_logs", AuditLog),
    ]
    for label, model in stmt_counts:
        cnt = (await db.execute(select(func.count(model.id)))).scalar() or 0
        counts[label] = cnt

    # check Milvus
    milvus_ok = False
    milvus_collections: dict[str, int] = {}
    try:
        from backend.vectors.milvus_client import get_client
        milvus = get_client()
        colls = milvus.list_collections()
        milvus_ok = True
        for c in colls:
            try:
                milvus_collections[c] = milvus.get_collection_stats(c)["row_count"]
            except Exception:
                milvus_collections[c] = -1
    except Exception:
        pass

    return SystemStatus(
        status="ok", version="0.1.0",
        database="sqlite", database_ok=True,
        milvus="localhost:19530", milvus_ok=milvus_ok,
        milvus_collections=milvus_collections,
        embed_backend="sentence-transformers", llm_provider="deepseek",
        ai_available=bool(__import__("backend.config", fromlist=["settings"]).settings.llm_api_key),
        tables=len(counts), counts=counts,
        checked_at=datetime.now(timezone.utc),
    )
