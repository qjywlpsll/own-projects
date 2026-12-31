"""Offer 管理服务（底座⑦）"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Application, Offer
from backend.infra.exceptions import NotFoundError, StateError
from backend.schemas.common import PageResult, scope_clause, resolve_sort, write_memory_atom
from backend.schemas.offer import (
    OfferCreate, OfferUpdate, OfferOut, OfferDetail,
    OfferListQuery, OfferStatusSetRequest, OfferStatusSetResult,
    SalaryAdviceRequest, SalaryAdviceResult, SalaryBreakdown,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)


async def create_offer(
    db: AsyncSession, payload: OfferCreate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> OfferOut:
    app = await db.get(Application, payload.application_id)
    if not app:
        raise NotFoundError("推荐流程", payload.application_id)

    # 自动版本号
    cnt = (await db.execute(
        select(func.count(Offer.id)).where(Offer.application_id == payload.application_id)
    )).scalar() or 0

    offer = Offer(
        application_id=payload.application_id,
        version=cnt + 1,
        salary_base=payload.salary_base,
        salary_months=payload.salary_months,
        bonus=payload.bonus,
        equity=payload.equity,
        benefits=payload.benefits,
        start_date=payload.start_date,
        status=payload.status,
        notes=payload.notes,
        sent_at=payload.sent_at,
        responded_at=payload.responded_at,
    )
    db.add(offer)
    await db.flush()

    if payload.advance_application:
        from backend.services.application_service import advance_stage
        from backend.schemas.application import StageAdvanceRequest
        try:
            await advance_stage(db, payload.application_id,
                                StageAdvanceRequest(to_stage="offer_pending",
                                                    reason="Offer已创建" if payload.status == "draft" else "Offer已发送"),
                                user_id=user_id, ip=ip)
        except StateError:
            pass

    await write_audit(db, user_id, "create", "offer", offer.id,
                      {"application_id": payload.application_id, "version": offer.version},
                      ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="application", entity_id=payload.application_id,
                            atom_type="action", content=f"创建 Offer v{offer.version}",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    # 薪资写回 application
    if payload.salary_base:
        app.offered_salary = payload.salary_base
        await db.flush()
    return await _to_out(db, offer)


async def update_offer(
    db: AsyncSession, offer_id: int, payload: OfferUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> OfferOut:
    offer = await _get(db, offer_id)
    for k in ("salary_base", "salary_months", "bonus", "equity", "benefits",
              "start_date", "status", "notes", "sent_at", "responded_at"):
        v = getattr(payload, k, None)
        if v is not None:
            setattr(offer, k, v)
    # 版本自增
    if any(getattr(payload, k, None) is not None for k in ("salary_base", "salary_months", "bonus", "equity", "benefits")):
        offer.version = offer.version + 1

    await write_audit(db, user_id, "update", "offer", offer_id,
                      {"version": offer.version, "status": offer.status}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="application", entity_id=offer.application_id,
                            atom_type="event", content=f"更新 Offer v{offer.version} (状态:{offer.status})",
                            source=actor_type, source_actor_id=user_id)
    # 新薪资写回 application
    if payload.salary_base:
        app = await db.get(Application, offer.application_id)
        if app:
            app.offered_salary = payload.salary_base
    await db.flush()
    return await _to_out(db, offer)


async def set_offer_status(
    db: AsyncSession, offer_id: int, req: OfferStatusSetRequest,
    *, user_id: int, ip: str | None = None,
) -> OfferStatusSetResult:
    offer = await _get(db, offer_id)
    old = offer.status
    offer.status = req.status
    await db.flush()

    app_stage_changed = False
    app_stage = None
    if req.advance_application and req.status in ("sent", "accepted"):
        from backend.services.application_service import advance_stage
        from backend.schemas.application import StageAdvanceRequest
        new_stage = "offer_sent" if req.status == "sent" else "offer_accepted"
        try:
            await advance_stage(db, offer.application_id,
                                StageAdvanceRequest(to_stage=new_stage, reason=req.reason or f"Offer {req.status}"),
                                user_id=user_id, ip=ip)
            app_stage_changed = True
            app_stage = new_stage
        except StateError:
            pass

    memory_id = None
    if req.write_memory:
        memory_id = await write_memory_atom(db, entity_type="application", entity_id=offer.application_id,
                                            atom_type="event",
                                            content=f"Offer 状态: {old} → {req.status}" + (f" ({req.reason})" if req.reason else ""),
                                            source="human", source_actor_id=user_id)
    await write_audit(db, user_id, "update", "offer", offer_id,
                      {"from": old, "to": req.status}, ip=ip)
    return OfferStatusSetResult(
        offer_id=offer_id, application_id=offer.application_id,
        from_status=old, to_status=req.status,
        version=offer.version or 1,
        application_stage_changed=app_stage_changed,
        application_stage=app_stage,
        memory_atom_id=memory_id,
    )


async def get_offer(db: AsyncSession, offer_id: int) -> OfferOut:
    return await _to_out(db, await _get(db, offer_id))


async def list_offers(
    db: AsyncSession, query: OfferListQuery,
    *, user_id: int, is_superuser: bool = False, data_scope: str = "all",
) -> PageResult[OfferOut]:
    stmt = select(Offer)
    if query.application_id:
        stmt = stmt.where(Offer.application_id == query.application_id)
    if query.status:
        stmt = stmt.where(Offer.status == query.status)
    cnt_stmt = select(func.count(Offer.id))
    cnt_stmt = _reapply(cnt_stmt, stmt, Offer)
    order = resolve_sort(Offer, query.sort_by, query.sort_order, default="created_at")
    stmt = stmt.order_by(order).offset(query.offset).limit(query.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [await _to_out(db, o) for o in rows]
    return PageResult.build(outs, total, query.page, query.page_size)


async def get_salary_advice(db: AsyncSession, req: SalaryAdviceRequest) -> SalaryAdviceResult:
    app = await db.get(Application, req.application_id)
    if not app:
        raise NotFoundError("推荐流程", req.application_id)
    from backend.db.models import Candidate, Job, Client
    cand = await db.get(Candidate, app.candidate_id)
    job = await db.get(Job, app.job_id)
    client = await db.get(Client, job.client_id) if job else None
    # 历史成交：已接受 offer 及之后的同岗位/同客户记录
    deal_rows = (await db.execute(
        select(Application).where(
            Application.id != app.id,
            Application.offered_salary.isnot(None),
            Application.stage.in_(["offer_accepted", "onboarding", "warranty", "completed"]),
        ).limit(50)
    )).scalars().all()
    historical = [
        {"application_id": a.id, "job_id": a.job_id, "offered_salary": a.offered_salary,
         "expected_salary": a.expected_salary, "stage": a.stage}
        for a in deal_rows
    ]
    market: dict[str, Any] = {}
    try:
        from backend.services.memory_service import aggregate_salary_ranges
        bands = await aggregate_salary_ranges(db)
        if bands:
            b = bands[0]
            market = {"p25": b.get("p25", b.get("min")), "p50": b.get("p50", b.get("avg")),
                      "p75": b.get("p75", b.get("max")), "min": b.get("min"), "max": b.get("max")}
    except Exception:  # noqa: BLE001
        pass

    ai: dict[str, Any] | None = None
    if req.use_ai:
        try:
            from backend.ai.tasks import salary_advice_ai
            ai = await salary_advice_ai({
                "job_category": (job.title if job else "") + ((" / " + job.department) if job and job.department else ""),
                "expected_salary": app.expected_salary or (cand.expected_salary if cand else None),
                "salary_min": job.salary_min if job else None,
                "salary_max": job.salary_max if job else None,
                "reference": historical,
            })
        except Exception as e:  # noqa: BLE001
            logger.warning("salary advice AI failed: %s", e)

    recommended_range: dict[str, Any] = {}
    acceptance = None
    tips: list[str] = []
    risks: list[str] = []
    if ai:
        rr = ai.get("recommended_range") or []
        if isinstance(rr, list) and len(rr) >= 2:
            low, high = float(rr[0]), float(rr[1])
            recommended_range = {"low": low, "optimal": round((low + high) / 2), "ceiling": high}
        elif isinstance(rr, dict):
            recommended_range = rr
        acceptance = ai.get("acceptance_probability")
        tips = [x for x in (ai.get("strategy"), ai.get("analysis")) if x]
        mr = ai.get("market_range") or []
        if isinstance(mr, list) and len(mr) >= 2 and not market:
            market = {"p25": mr[0], "p50": (mr[0] + mr[1]) / 2, "p75": mr[1]}

    if not recommended_range and job:
        lo = job.salary_min or (app.expected_salary or 0)
        hi = job.salary_max or (app.expected_salary or 0)
        if lo or hi:
            recommended_range = {"low": lo, "optimal": round((lo + hi) / 2), "ceiling": hi}
    if not tips:
        exp = app.expected_salary or (cand.expected_salary if cand else None)
        if exp and job and job.salary_max and exp > job.salary_max:
            risks.append("候选人期望高于岗位预算上限，需要提前管理预期")
            tips.append("先确认候选人对总包/期权/成长空间的关注点，再谈现金部分")
        else:
            tips.append("候选人期望在预算内，可重点谈入职时间与稳定性")
        tips.append("参考历史成交区间给出建议区间，保留 5-10% 谈判空间")

    return SalaryAdviceResult(
        application_id=req.application_id,
        candidate_name=cand.name if cand else "",
        job_title=job.title if job else "",
        client_name=client.name if client else "",
        candidate_on_resume=app.expected_salary or (cand.expected_salary if cand else None),
        client_budget={"min": job.salary_min if job else None, "max": job.salary_max if job else None},
        market_band=market,
        historical_deals=historical,
        recommended_range=recommended_range,
        acceptance_probability=acceptance,
        negotiation_tips=tips,
        risks=risks,
        generated_by="ai" if ai else "rule",
        generated_at=datetime.now(timezone.utc),
    )


# ─── helpers ─────────────────────────────────────────────
async def _get(db: AsyncSession, offer_id: int) -> Offer:
    row = (await db.execute(select(Offer).where(Offer.id == offer_id))).scalar_one_or_none()
    if not row:
        raise NotFoundError("Offer", offer_id)
    return row


async def _to_out(db: AsyncSession, offer: Offer) -> OfferOut:
    bd = SalaryBreakdown(base=offer.salary_base, months=offer.salary_months,
                         annual_base=offer.salary_base * offer.salary_months if offer.salary_base and offer.salary_months else None,
                         bonus=offer.bonus, equity=offer.equity)
    return OfferOut(
        id=offer.id, application_id=offer.application_id,
        version=offer.version or 1,
        salary_base=offer.salary_base, salary_months=offer.salary_months,
        bonus=offer.bonus, equity=offer.equity, benefits=offer.benefits,
        start_date=offer.start_date, status=offer.status or "draft",
        sent_at=offer.sent_at, responded_at=offer.responded_at,
        notes=offer.notes, created_at=offer.created_at, updated_at=offer.updated_at,
        salary_breakdown=bd,
    )


def _reapply(count_base: Any, filter_stmt: Any, model: Any) -> Any:
    if not hasattr(filter_stmt, "whereclause"):
        return count_base
    for clause in (filter_stmt.whereclause.operands if hasattr(filter_stmt.whereclause, "operands")
                   else [filter_stmt.whereclause]):
        if clause is not None and not isinstance(clause, bool):
            count_base = count_base.where(clause)
    return count_base
