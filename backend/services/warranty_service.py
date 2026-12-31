"""质保管理服务（底座⑧）

职责：创建质保 → 管理回访节点(7/30/60/90天) → 标记风险 → 尾款状态 → 提醒。
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Application, Client, Warranty
from backend.infra.exceptions import NotFoundError, StateError
from backend.schemas.common import PageResult, scope_clause, resolve_sort, write_memory_atom
from backend.schemas.warranty import (
    WarrantyCreate, WarrantyUpdate, WarrantyOut, WarrantyDetail, WarrantyCheckpoint,
    WarrantyListQuery, CheckpointUpdateRequest, RiskSignalInput,
    WarrantyReminder, WarrantyStats,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)

DEFAULT_CHECKPOINT_DAYS = [7, 30, 60, 90]
CHECKPOINT_LABELS = {7: "7天首访", 30: "30天回访", 60: "60天跟踪", 90: "90天终访"}


async def create_warranty(
    db: AsyncSession,
    payload: WarrantyCreate | None = None,
    *,
    application_id: int | None = None,
    client_id: int | None = None,
    user_id: int = 0,
    actor_type: str = "human",
    ip: str | None = None,
) -> WarrantyOut:
    if payload is not None:
        app_id = payload.application_id
        cl_id = payload.client_id
        warranty_days = payload.warranty_days
        start_date = payload.start_date or date.today()
        cps = payload.custom_checkpoints or DEFAULT_CHECKPOINT_DAYS
        adv = payload.advance_application
    else:
        app_id = application_id or 0
        cl_id = client_id or 0
        warranty_days = 90
        start_date = date.today()
        cps = DEFAULT_CHECKPOINT_DAYS
        adv = True

    app = await db.get(Application, app_id)
    if not app:
        raise NotFoundError("推荐流程", app_id)

    # 去重
    existing = (await db.execute(
        select(Warranty).where(Warranty.application_id == app_id)
    )).scalar_one_or_none()
    if existing:
        return await _to_out(db, existing)

    w = Warranty(
        application_id=app_id,
        client_id=cl_id,
        warranty_days=warranty_days,
        start_date=start_date,
        end_date=start_date + timedelta(days=warranty_days),
        status="active",
        risk_level="low",
        final_payment_status="pending",
    )
    # 生成 checkpoints
    ckpts: list[dict] = []
    for d in sorted(cps):
        if 1 <= d <= warranty_days:
            ckpts.append({
                "day": d,
                "label": CHECKPOINT_LABELS.get(d, f"{d}天"),
                "status": "pending",
                "scheduled_date": (start_date + timedelta(days=d)).isoformat(),
            })
    w.checkpoints = ckpts
    db.add(w)
    await db.flush()

    if adv:
        from backend.services.application_service import advance_stage
        from backend.schemas.application import StageAdvanceRequest
        try:
            await advance_stage(db, app_id,
                                StageAdvanceRequest(to_stage="warranty", reason="质保期开始"),
                                user_id=user_id, ip=ip)
        except StateError:
            pass

    await write_audit(db, user_id, "create", "warranty", w.id,
                      {"application_id": app_id, "days": warranty_days},
                      ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="application", entity_id=app_id,
                            atom_type="action", content=f"质保开始，{warranty_days}天",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, w)


async def update_warranty(
    db: AsyncSession, warranty_id: int, payload: WarrantyUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> WarrantyOut:
    w = await _get(db, warranty_id)
    for k in ("warranty_days", "start_date", "end_date", "status", "risk_level",
              "risk_signals", "final_payment_status", "final_payment_amount", "notes"):
        v = getattr(payload, k, None)
        if v is not None:
            setattr(w, k, v)
    await write_audit(db, user_id, "update", "warranty", warranty_id, {"status": w.status}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="application", entity_id=w.application_id,
                            atom_type="event", content=f"质保更新: 状态={w.status} 风险={w.risk_level}",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, w)


async def update_checkpoint(
    db: AsyncSession, req: CheckpointUpdateRequest,
    *, user_id: int, actor_type: str = "human",
) -> WarrantyOut:
    w = await _get(db, req.warranty_id)
    # JSON 列必须换新对象再赋值：直接改原 dict 的话 SQLAlchemy 认为没变化，UPDATE 不会落库
    import copy
    ckpts = copy.deepcopy(list(w.checkpoints or []))
    found = False
    for cp in ckpts:
        if cp.get("day") == req.day:
            cp["status"] = req.status
            cp["result"] = req.result
            cp["notes"] = req.notes
            cp["completed_at"] = datetime.now(timezone.utc).isoformat()
            found = True
            break
    if not found:
        raise NotFoundError("回访节点", req.day)
    w.checkpoints = ckpts
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(w, "checkpoints")

    # 自动更新风险
    if req.update_risk:
        await _recalc_risk(w)
    await db.flush()

    await write_memory_atom(db, entity_type="application", entity_id=w.application_id,
                            atom_type="event",
                            content=f"回访 {req.day}天: {req.status}" + (f" - {req.result}" if req.result else ""),
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, w)


async def mark_risk(
    db: AsyncSession, warranty_id: int, sig: RiskSignalInput,
    *, user_id: int, actor_type: str = "human",
) -> WarrantyOut:
    w = await _get(db, warranty_id)
    w.risk_signals = sig.signals
    await _recalc_risk(w)
    await db.flush()
    await write_memory_atom(db, entity_type="application", entity_id=w.application_id,
                            atom_type="event",
                            content=f"风险标记: {w.risk_level}" + (f" ({sig.reason})" if sig.reason else ""),
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, w)


async def get_warranty(db: AsyncSession, warranty_id: int) -> WarrantyOut:
    return await _to_out(db, await _get(db, warranty_id))


async def list_warranties(
    db: AsyncSession, query: WarrantyListQuery,
    *, user_id: int, is_superuser: bool = False, data_scope: str = "all",
) -> PageResult[WarrantyOut]:
    stmt = select(Warranty)
    if query.application_id:
        stmt = stmt.where(Warranty.application_id == query.application_id)
    if query.client_id:
        stmt = stmt.where(Warranty.client_id == query.client_id)
    if query.status:
        stmt = stmt.where(Warranty.status == query.status)
    if query.risk_level:
        stmt = stmt.where(Warranty.risk_level == query.risk_level)
    if query.final_payment_status:
        stmt = stmt.where(Warranty.final_payment_status == query.final_payment_status)
    cnt_stmt = select(func.count(Warranty.id))
    cnt_stmt = _reapply(cnt_stmt, stmt, Warranty)
    order = resolve_sort(Warranty, query.sort_by, query.sort_order, default="created_at")
    stmt = stmt.order_by(order).offset(query.offset).limit(query.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [await _to_out(db, r) for r in rows]
    return PageResult.build(outs, total, query.page, query.page_size)


async def get_stats(db: AsyncSession) -> WarrantyStats:
    stmt = select(Warranty)
    rows = (await db.execute(stmt)).scalars().all()
    total = len(rows)
    active = sum(1 for r in rows if r.status == "active")
    completed = sum(1 for r in rows if r.status == "completed")
    breached = sum(1 for r in rows if r.status == "breached")
    pending_payment = sum(1 for r in rows if r.final_payment_status == "pending")
    paid = sum(1 for r in rows if r.final_payment_status == "paid")
    return WarrantyStats(
        total=total, active=active, completed=completed, breached=breached,
        completed_rate=completed / total if total else 0,
        payment_pending=pending_payment, payment_paid=paid,
    )


# ─── helpers ─────────────────────────────────────────────
async def _get(db: AsyncSession, warranty_id: int) -> Warranty:
    row = (await db.execute(select(Warranty).where(Warranty.id == warranty_id))).scalar_one_or_none()
    if not row:
        raise NotFoundError("质保", warranty_id)
    return row


async def _to_out(db: AsyncSession, w: Warranty) -> WarrantyOut:
    ckpts_raw = w.checkpoints or []
    ckpts = [WarrantyCheckpoint(
        label=cp.get("label", f"{cp.get('day', 0)}天"),
        day=int(cp.get("day", 0)),
        status=cp.get("status", "pending"),
        scheduled_date=cp.get("scheduled_date"),
        result=cp.get("result"),
        notes=cp.get("notes"),
    ) for cp in ckpts_raw]

    today = date.today()
    overdue_ckpts: list[WarrantyCheckpoint] = []
    for c in ckpts:
        try:
            sd = date.fromisoformat(c.scheduled_date) if c.scheduled_date else None
            if sd and sd < today and c.status in ("pending", "skipped"):
                overdue_ckpts.append(c)
        except Exception:
            pass

    days_remaining = None
    if w.end_date:
        days_remaining = (w.end_date - today).days

    return WarrantyOut(
        id=w.id, application_id=w.application_id, client_id=w.client_id,
        warranty_days=w.warranty_days or 90,
        start_date=w.start_date, end_date=w.end_date,
        status=w.status or "active", checkpoints=ckpts,
        risk_level=w.risk_level or "low", risk_signals=w.risk_signals,
        final_payment_status=w.final_payment_status or "pending",
        final_payment_amount=w.final_payment_amount,
        days_remaining=days_remaining,
        days_since_start=(today - w.start_date).days if w.start_date else None,
        overdue_checkpoints=overdue_ckpts,
        notes=w.notes, created_at=w.created_at, updated_at=w.updated_at,
    )


async def _recalc_risk(w: Warranty) -> None:
    """基于 risk_signals + overdue checkpoints 自动更新 risk_level"""
    ckpts = w.checkpoints or []
    overdue = 0
    today = date.today()
    for cp in ckpts:
        try:
            sd = date.fromisoformat(cp["scheduled_date"]) if cp.get("scheduled_date") else None
            if sd and sd < today and cp.get("status") in ("pending", "skipped"):
                overdue += 1
        except Exception:
            pass
    signals = w.risk_signals or {}
    signal_count = len([v for v in signals.values() if v]) if isinstance(signals, dict) else 0

    if signal_count >= 3 or overdue >= 3:
        w.risk_level = "critical"
    elif signal_count >= 2 or overdue >= 2:
        w.risk_level = "high"
    elif signal_count >= 1 or overdue >= 1:
        w.risk_level = "medium"
    else:
        w.risk_level = "low"


def _reapply(count_base: Any, filter_stmt: Any, model: Any) -> Any:
    if not hasattr(filter_stmt, "whereclause"):
        return count_base
    for clause in (filter_stmt.whereclause.operands if hasattr(filter_stmt.whereclause, "operands")
                   else [filter_stmt.whereclause]):
        if clause is not None and not isinstance(clause, bool):
            count_base = count_base.where(clause)
    return count_base
