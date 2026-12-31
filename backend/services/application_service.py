"""推荐流程服务（底座⑤）

核心：13 态状态机 + 合法性校验 + 事件流水 + 记忆 + 审计 + 简历隔离。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Application, ApplicationEvent, Candidate, Job, Client, CandidateTag
from backend.infra.exceptions import NotFoundError, DuplicateError, StateError
from backend.schemas.common import PageResult, scope_clause, resolve_sort, write_memory_atom, ensure_utc
from backend.schemas.application import (
    STAGE_CODES, STAGE_NAMES,
    ApplicationCreate, ApplicationUpdate, ApplicationOut, ApplicationDetail,
    ApplicationEventOut, ApplicationEventCreate,
    ApplicationStatusUpdate, ApplicationPriorityUpdate,
    StageAdvanceRequest, StageAdvanceResult,
    StageInfo, StageMachineOut,
    ApplicationListQuery, ApplicationBoardOut, ApplicationStageStat,
    ApplicationTimelineItem,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)

# ── 状态机定义 ──
TRANSITIONS: dict[str, set[str]] = {
    "screening": {"intent_confirmed", "failed", "withdrawn"},
    "intent_confirmed": {"recommended", "failed", "withdrawn", "screening"},
    "recommended": {"interview_scheduled", "failed", "withdrawn", "intent_confirmed"},
    "interview_scheduled": {"interviewing", "failed", "withdrawn"},
    "interviewing": {"interview_passed", "interview_scheduled", "failed", "withdrawn"},
    "interview_passed": {"offer_pending", "failed", "withdrawn", "interviewing"},
    "offer_pending": {"offer_sent", "failed", "withdrawn"},
    "offer_sent": {"offer_accepted", "offer_pending", "failed", "withdrawn", "expired"},
    "offer_accepted": {"onboarding", "failed", "withdrawn"},
    "onboarding": {"warranty", "failed", "withdrawn"},
    "warranty": {"completed", "failed", "withdrawn"},
    "completed": set(),
    "failed": {"screening"},
    "withdrawn": {"screening"},
}
TERMINAL_STAGES = frozenset({"completed", "failed", "withdrawn"})

STATUS_TRANSITIONS: dict[str, set[str]] = {
    "active": {"blocked", "frozen", "closed"},
    "blocked": {"active", "frozen", "closed"},
    "frozen": {"active", "blocked", "closed"},
    "closed": {"active"},
}

STAGE_CATEGORY: dict[str, str] = {
    "screening": "筛选", "intent_confirmed": "筛选", "recommended": "推荐",
    "interview_scheduled": "面试", "interviewing": "面试", "interview_passed": "面试",
    "offer_pending": "Offer", "offer_sent": "Offer", "offer_accepted": "Offer",
    "onboarding": "入职", "warranty": "质保",
    "completed": "终态", "failed": "终态", "withdrawn": "终态",
}


def can_transition(from_stage: str, to_stage: str) -> bool:
    return to_stage in TRANSITIONS.get(from_stage, set())


def next_stages(stage: str) -> list[str]:
    return sorted(TRANSITIONS.get(stage, set()))


def validate_transition(from_stage: str, to_stage: str, force: bool = False) -> None:
    if force:
        if to_stage not in STAGE_NAMES:
            raise StateError(f"不存在的阶段: {to_stage}")
        return
    if not can_transition(from_stage, to_stage):
        allowed = ", ".join(next_stages(from_stage) or ["无"])
        raise StateError(f"状态机不允许 {from_stage} → {to_stage}（允许: {allowed}）")


async def create_application(
    db: AsyncSession,
    payload: ApplicationCreate,
    *,
    user_id: int,
    actor_type: str = "human",
    ip: str | None = None,
) -> ApplicationOut:
    # 验证实体存在
    c = await db.get(Candidate, payload.candidate_id)
    if not c:
        raise NotFoundError("候选人", payload.candidate_id)
    j = await db.get(Job, payload.job_id)
    if not j:
        raise NotFoundError("岗位", payload.job_id)

    # 简历隔离校验
    if c.purchased_by_client_id is not None and c.purchased_by_client_id != j.client_id:
        raise StateError(
            f"候选人 #{c.id} 的简历属于客户 #{c.purchased_by_client_id}，"
            f"不能推荐给客户 #{j.client_id} 的岗位"
        )

    # 重复检查
    dup_stmt = select(Application).where(
        Application.candidate_id == payload.candidate_id,
        Application.job_id == payload.job_id,
        Application.stage.notin_(TERMINAL_STAGES),
    )
    dup = (await db.execute(dup_stmt)).scalar_one_or_none()
    if dup:
        raise DuplicateError("推荐流程", "candidate+job",
                             f"#{payload.candidate_id}+#{payload.job_id} (已存在 stage={dup.stage})")

    if payload.stage not in STAGE_NAMES:
        raise StateError(f"不存在的阶段: {payload.stage}")

    app = Application(
        candidate_id=payload.candidate_id,
        job_id=payload.job_id,
        owner_id=user_id,
        stage=payload.stage,
        priority=payload.priority,
        match_score=payload.match_score,
        match_reason=payload.match_reason,
        match_details=payload.match_details,
        expected_salary=payload.expected_salary,
        notes=payload.notes,
    )
    db.add(app)
    await db.flush()

    # 创建事件
    evt = ApplicationEvent(
        application_id=app.id,
        event_type="stage_change",
        from_stage=None,
        to_stage=app.stage,
        actor_type=actor_type,
        actor_id=user_id,
        content=f"创建推荐: {c.name} → {j.title}",
    )
    db.add(evt)

    await write_audit(db, user_id, "create", "application", app.id,
                      {"candidate_id": c.id, "job_id": j.id, "stage": app.stage},
                      ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="application", entity_id=app.id,
                            atom_type="action", content=f"创建推荐 #{app.id}：{c.name} → {j.title}",
                            source=actor_type, source_actor_id=user_id,
                            related_client_id=j.client_id, related_job_id=j.id)
    await db.flush()
    return await _to_out(db, app)


async def advance_stage(
    db: AsyncSession,
    application_id: int,
    req: StageAdvanceRequest,
    *,
    user_id: int,
    ip: str | None = None,
) -> StageAdvanceResult:
    app = await _get(db, application_id)
    from_stage = app.stage
    validate_transition(from_stage, req.to_stage, req.force)

    app.stage = req.to_stage
    app.updated_at = datetime.now(timezone.utc)
    if req.to_stage == "completed":
        # 候选人成功入职并通过质保 → 人才库状态标记为 placed
        cand = await db.get(Candidate, app.candidate_id)
        if cand is not None and cand.status != "placed":
            cand.status = "placed"

    evt = ApplicationEvent(
        application_id=app.id,
        event_type="stage_change",
        from_stage=from_stage,
        to_stage=req.to_stage,
        actor_type=req.actor_type,
        actor_id=user_id,
        content=req.reason or f"阶段推进: {STAGE_NAMES.get(from_stage, from_stage)} → {STAGE_NAMES.get(req.to_stage, req.to_stage)}",
    )
    db.add(evt)
    await db.flush()

    side_effects: list[str] = []
    if req.to_stage == "warranty":
        try:
            from backend.services.warranty_service import create_warranty
            job = await db.get(Job, app.job_id)
            await create_warranty(db, None, application_id=app.id,
                                  client_id=int(job.client_id if job else 0),
                                  user_id=user_id, ip=ip)
            side_effects.append("auto_create_warranty")
        except Exception:
            side_effects.append("auto_create_warranty_skipped")

    await write_audit(db, user_id, "advance_stage", "application", app.id,
                      {"from": from_stage, "to": req.to_stage, "reason": req.reason},
                      ip=ip, actor_type=req.actor_type)
    await write_memory_atom(db, entity_type="application", entity_id=app.id,
                            atom_type="event",
                            content=f"阶段推进 {STAGE_NAMES.get(from_stage, from_stage)} → {STAGE_NAMES.get(req.to_stage, req.to_stage)}"
                                    + (f": {req.reason}" if req.reason else ""),
                            source=req.actor_type, source_actor_id=user_id,
                            related_job_id=app.job_id)
    await db.flush()

    return StageAdvanceResult(
        application_id=app.id,
        from_stage=from_stage, to_stage=req.to_stage,
        from_stage_name=STAGE_NAMES.get(from_stage, from_stage),
        to_stage_name=STAGE_NAMES.get(req.to_stage, req.to_stage),
        allowed=True, forced=req.force,
        event_id=evt.id,
        side_effects=side_effects,
        next_stages=next_stages(req.to_stage),
        message=f"已推进 {from_stage} → {req.to_stage}",
    )


async def update_status(
    db: AsyncSession, application_id: int, payload: ApplicationStatusUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> ApplicationOut:
    app = await _get(db, application_id)
    old = app.status
    if old != payload.status:
        allowed = STATUS_TRANSITIONS.get(old, set())
        if payload.status not in allowed:
            raise StateError(f"状态不允许 {old} → {payload.status}（允许: {', '.join(allowed)}）")
        app.status = payload.status
        evt = ApplicationEvent(
            application_id=app.id, event_type="status_change",
            from_stage=old, to_stage=payload.status,
            actor_type=actor_type, actor_id=user_id,
            content=payload.reason or f"状态变更 {old} → {payload.status}",
        )
        db.add(evt)
        await write_audit(db, user_id, "update", "application", app.id,
                          {"status": {"from": old, "to": payload.status}}, ip=ip, actor_type=actor_type)
        await db.flush()
    return await _to_out(db, app)


async def set_priority(
    db: AsyncSession, application_id: int, payload: ApplicationPriorityUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> ApplicationOut:
    app = await _get(db, application_id)
    old = app.priority
    app.priority = payload.priority
    evt = ApplicationEvent(
        application_id=app.id, event_type="priority_change",
        actor_type=actor_type, actor_id=user_id,
        content=payload.reason or f"优先级变更 {old} → {payload.priority}",
    )
    db.add(evt)
    await write_memory_atom(db, entity_type="application", entity_id=app.id,
                            atom_type="event",
                            content=f"优先级 {old}→{payload.priority}"
                                    + (f": {payload.reason}" if payload.reason else ""),
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, app)


async def update_application(
    db: AsyncSession, application_id: int, payload: ApplicationUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> ApplicationOut:
    app = await _get(db, application_id)
    for k in ("match_score", "match_reason", "match_details", "expected_salary",
              "offered_salary", "notes", "owner_id"):
        v = getattr(payload, k, None)
        if v is not None:
            setattr(app, k, v)
    if payload.reason:
        evt = ApplicationEvent(
            application_id=app.id, event_type="note",
            actor_type=actor_type, actor_id=user_id,
            content=payload.reason,
        )
        db.add(evt)
    await db.flush()
    return await _to_out(db, app)


async def record_event(
    db: AsyncSession, application_id: int, payload: ApplicationEventCreate,
    *, user_id: int,
) -> ApplicationEventOut:
    app = await _get(db, application_id)
    evt = ApplicationEvent(
        application_id=app.id,
        event_type=payload.event_type,
        from_stage=payload.from_stage,
        to_stage=payload.to_stage,
        actor_type=payload.actor_type,
        actor_id=user_id,
        content=payload.content,
        event_metadata=payload.metadata,
    )
    db.add(evt)
    await db.flush()
    return _event_to_out(evt)


async def get_application(db: AsyncSession, application_id: int) -> ApplicationOut:
    return await _to_out(db, await _get(db, application_id))


async def ai_match_application(
    db: AsyncSession, application_id: int,
    *, user_id: int | None = None, ip: str | None = None,
) -> ApplicationOut:
    """对一条推荐单重新做 AI 人岗匹配（打分 + 推荐理由 + 风险点），结果写回 application。"""
    app = await _get(db, application_id)
    cand = await db.get(Candidate, app.candidate_id)
    job = await db.get(Job, app.job_id)
    if not cand or not job:
        raise NotFoundError("候选人/岗位", application_id)
    tags = (await db.execute(
        select(CandidateTag).where(CandidateTag.candidate_id == cand.id)
    )).scalars().all()
    cand_data = {
        "candidate_id": cand.id, "name": cand.name,
        "current_company": cand.current_company, "current_title": cand.current_title,
        "years_experience": cand.years_experience, "education": cand.education,
        "school": cand.school, "city": cand.city,
        "expected_salary": app.expected_salary or cand.expected_salary,
        "summary": cand.summary,
        "skills": [t.tag_value for t in tags if t.tag_key == "skill"],
        "tags": [f"{t.tag_key}:{t.tag_value}" for t in tags],
    }
    job_data = {
        "title": job.title, "department": job.department, "city": job.city,
        "salary_min": job.salary_min, "salary_max": job.salary_max,
        "profile": job.profile or {},
        "jd_excerpt": (job.jd_raw or "")[:3000],
    }
    generated_by = "rule"
    try:
        from backend.ai.tasks import match_scoring_ai
        results = await match_scoring_ai(job_data, [cand_data])
    except Exception as e:  # noqa: BLE001
        logger.warning("ai_match_application failed: %s", e)
        results = None
    if results:
        item = next((x for x in results if str(x.get("candidate_id")) == str(cand.id)), results[0])
        if item.get("match_score") is not None:
            app.match_score = max(0.0, min(100.0, float(item["match_score"])))
        if item.get("match_reason"):
            app.match_reason = str(item["match_reason"])[:4000]
        if item.get("match_details"):
            app.match_details = item["match_details"]
        generated_by = "ai"
        evt = ApplicationEvent(
            application_id=app.id, event_type="ai_action",
            actor_type="ai_executor", actor_id=user_id,
            content=f"AI 人岗匹配：{app.match_score} 分 — {(app.match_reason or '')[:200]}",
        )
        db.add(evt)
        await write_memory_atom(
            db, entity_type="application", entity_id=app.id, atom_type="ai_action",
            content=f"AI 匹配打分 {app.match_score}：{(app.match_reason or '')[:300]}",
            structured_data={"match_score": app.match_score, "match_details": app.match_details},
            source="ai", source_actor_id=user_id,
            related_job_id=job.id, related_client_id=job.client_id,
        )
    if user_id:
        await write_audit(db, user_id, "ai_match", "application", app.id,
                          {"generated_by": generated_by, "score": app.match_score}, ip=ip, actor_type="human")
    await db.flush()
    out = await _to_out(db, app)
    # 通过响应模型外的临时属性带回生成来源（模型 extra=ignore 不会序列化，此处仅前端可读 match_reason/score）
    return out


async def get_application_detail(db: AsyncSession, application_id: int) -> ApplicationDetail:
    app = await _get(db, application_id)
    out = await _to_out(db, app)
    events = (await db.execute(
        select(ApplicationEvent).where(ApplicationEvent.application_id == app.id).order_by(ApplicationEvent.created_at.desc())
    )).scalars().all()
    event_outs = [_event_to_out(e) for e in events]

    from backend.db.models import Interview, Offer, Warranty
    interviews = (await db.execute(
        select(Interview).where(Interview.application_id == app.id).order_by(Interview.round_num)
    )).scalars().all()
    offers = (await db.execute(
        select(Offer).where(Offer.application_id == app.id).order_by(Offer.version)
    )).scalars().all()
    warranty = (await db.execute(
        select(Warranty).where(Warranty.application_id == app.id).order_by(Warranty.id.desc())
    )).scalars().first()
    cand = await db.get(Candidate, app.candidate_id)
    job = await db.get(Job, app.job_id)

    def _dump(rows):
        return [{c.name: getattr(r, c.name) for c in r.__table__.columns} for r in rows]

    return ApplicationDetail(
        **out.model_dump(),
        events=event_outs,
        interviews=_dump(interviews),
        offers=_dump(offers),
        warranty=_dump([warranty])[0] if warranty else None,
        candidate=(
            {"id": cand.id, "name": cand.name, "phone": cand.phone, "email": cand.email,
             "city": cand.city, "education": cand.education, "school": cand.school,
             "years_experience": cand.years_experience, "current_company": cand.current_company,
             "current_title": cand.current_title, "expected_salary": cand.expected_salary,
             "purchased_by_client_id": cand.purchased_by_client_id}
            if cand else None
        ),
        job=(
            {"id": job.id, "title": job.title, "client_id": job.client_id,
             "city": job.city, "salary_min": job.salary_min, "salary_max": job.salary_max,
             "profile": job.profile}
            if job else None
        ),
    )


async def list_applications(
    db: AsyncSession, query: ApplicationListQuery,
    *, user_id: int, is_superuser: bool = False, data_scope: str = "all",
) -> PageResult[ApplicationOut]:
    sc = scope_clause(Application, user_id=user_id, is_superuser=is_superuser, data_scope=data_scope)
    stmt = select(Application).where(True)
    if query.stage:
        stmt = stmt.where(Application.stage == query.stage)
    if query.stages:
        stmt = stmt.where(Application.stage.in_(query.stages))
    if query.status:
        stmt = stmt.where(Application.status == query.status)
    if query.priority is not None:
        stmt = stmt.where(Application.priority == query.priority)
    if query.job_id:
        stmt = stmt.where(Application.job_id == query.job_id)
    if query.candidate_id:
        stmt = stmt.where(Application.candidate_id == query.candidate_id)
    if query.owner_id:
        stmt = stmt.where(Application.owner_id == query.owner_id)
    if query.only_mine and user_id:
        stmt = stmt.where(Application.owner_id == user_id)
    if sc is not None:
        stmt = stmt.where(sc)

    cnt_stmt = select(func.count(Application.id))
    cnt_stmt = _reapply(cnt_stmt, stmt, Application)
    order = resolve_sort(Application, query.sort_by, query.sort_order, default="updated_at")
    stmt = stmt.order_by(order).offset(query.offset).limit(query.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [await _to_out(db, a) for a in rows]
    return PageResult.build(outs, total, query.page, query.page_size)


async def get_board(db: AsyncSession, *, user_id: int) -> ApplicationBoardOut:
    stmt = select(Application)
    rows = (await db.execute(stmt)).scalars().all()
    columns: dict[str, list[ApplicationOut]] = {s: [] for s in STAGE_CODES}
    by_stage: dict[str, int] = {s: 0 for s in STAGE_CODES}
    for a in rows:
        columns.setdefault(a.stage or "screening", []).append(await _to_out(db, a))
        by_stage[a.stage or "screening"] = (by_stage.get(a.stage, 0) + 1)

    now = datetime.now(timezone.utc)
    stage_stats: list[ApplicationStageStat] = []
    for s in STAGE_CODES:
        apps = columns.get(s, [])
        oldest = 0
        for a in apps:
            if a.created_at:
                d = (now - ensure_utc(a.created_at)).days
                if d > oldest:
                    oldest = d
        stage_stats.append(ApplicationStageStat(
            stage=s, stage_name=STAGE_NAMES.get(s, s),
            count=len(apps), oldest_days=oldest,
        ))
    return ApplicationBoardOut(
        total=len(rows),
        active=sum(1 for a in rows if (a.status or "active") == "active" and (a.stage or "screening") not in TERMINAL_STAGES),
        blocked=sum(1 for a in rows if a.status == "blocked"),
        frozen=sum(1 for a in rows if a.status == "frozen"),
        closed=sum(1 for a in rows if a.status == "closed"),
        need_attention=sum(1 for a in rows if (a.priority or 0) >= 2 or a.status in ("blocked", "frozen")),
        stages=stage_stats,
        columns={k: v[:20] for k, v in columns.items()},
        generated_at=now,
    )


async def get_timeline(db: AsyncSession, application_id: int) -> list[ApplicationTimelineItem]:
    events = (await db.execute(
        select(ApplicationEvent).where(ApplicationEvent.application_id == application_id)
        .order_by(ApplicationEvent.created_at.asc())
    )).scalars().all()
    return [
        ApplicationTimelineItem(
            id=e.id, at=e.created_at, event_type=e.event_type or "",
            title=f"{STAGE_NAMES.get(e.from_stage or '', e.from_stage or '')} → {STAGE_NAMES.get(e.to_stage or '', e.to_stage or '')}" if e.event_type == "stage_change" else e.event_type,
            content=e.content, actor_type=e.actor_type or "system",
            from_stage=e.from_stage, to_stage=e.to_stage,
        )
        for e in events
    ]


def get_stage_machine() -> StageMachineOut:
    stages: list[StageInfo] = []
    for i, code in enumerate(STAGE_CODES):
        stages.append(StageInfo(
            code=code, name=STAGE_NAMES.get(code, code),
            order=i, is_terminal=code in TERMINAL_STAGES,
            next=next_stages(code),
            category=STAGE_CATEGORY.get(code, ""),
        ))
    return StageMachineOut(
        stages=stages,
        transitions={k: sorted(v) for k, v in TRANSITIONS.items()},
        terminal=sorted(TERMINAL_STAGES),
        statuses=["active", "blocked", "frozen", "closed"],
        stage_names=STAGE_NAMES,
    )


# ─── helpers ─────────────────────────────────────────────
def _event_to_out(e: ApplicationEvent) -> ApplicationEventOut:
    """手动构造事件输出：避免 ORM 的 .metadata（SQLAlchemy MetaData）与业务 metadata 字段冲突。"""
    return ApplicationEventOut(
        id=e.id,
        application_id=e.application_id,
        event_type=e.event_type,
        from_stage=e.from_stage,
        to_stage=e.to_stage,
        from_stage_name=STAGE_NAMES.get(e.from_stage or "", e.from_stage or "") or None,
        to_stage_name=STAGE_NAMES.get(e.to_stage or "", e.to_stage or "") or None,
        actor_type=e.actor_type or "system",
        actor_id=e.actor_id,
        content=e.content,
        metadata=e.event_metadata,
        created_at=e.created_at,
    )


async def _get(db: AsyncSession, application_id: int) -> Application:
    stmt = select(Application).where(Application.id == application_id)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if not row:
        raise NotFoundError("推荐流程", application_id)
    return row


async def _to_out(db: AsyncSession, a: Application) -> ApplicationOut:
    cand = await db.get(Candidate, a.candidate_id)
    job = await db.get(Job, a.job_id)
    client = await db.get(Client, job.client_id) if job else None
    days = 0
    if a.updated_at:
        ref = a.updated_at if a.updated_at.tzinfo else a.updated_at.replace(tzinfo=timezone.utc)
        days = max(0, (datetime.now(timezone.utc) - ref).days)
    from backend.db.models import Interview, Offer, Warranty
    interview_count = (await db.execute(
        select(func.count(Interview.id)).where(Interview.application_id == a.id)
    )).scalar() or 0
    offer_count = (await db.execute(
        select(func.count(Offer.id)).where(Offer.application_id == a.id)
    )).scalar() or 0
    has_warranty = bool((await db.execute(
        select(func.count(Warranty.id)).where(Warranty.application_id == a.id)
    )).scalar() or 0)
    return ApplicationOut(
        id=a.id, candidate_id=a.candidate_id, job_id=a.job_id,
        owner_id=a.owner_id, stage=a.stage or "screening",
        stage_name=STAGE_NAMES.get(a.stage or "", a.stage or ""),
        status=a.status or "active",
        priority=a.priority or 0,
        priority_label={0: "正常", 1: "紧急", 2: "客户催"}.get(a.priority or 0, "正常"),
        match_score=a.match_score, match_reason=a.match_reason,
        match_details=a.match_details,
        expected_salary=a.expected_salary, offered_salary=a.offered_salary,
        notes=a.notes, created_at=a.created_at, updated_at=a.updated_at,
        candidate_name=cand.name if cand else None,
        candidate_city=cand.city if cand else None,
        candidate_title=cand.current_title if cand else None,
        job_title=job.title if job else None,
        client_id=job.client_id if job else None,
        client_name=client.name if client else None,
        days_in_stage=days,
        next_stages=next_stages(a.stage or "screening"),
        interview_count=int(interview_count),
        offer_count=int(offer_count),
        has_warranty=has_warranty,
    )


def _reapply(count_base: Any, filter_stmt: Any, model: Any) -> Any:
    if not hasattr(filter_stmt, "whereclause"):
        return count_base
    for clause in (filter_stmt.whereclause.operands if hasattr(filter_stmt.whereclause, "operands")
                   else [filter_stmt.whereclause]):
        if clause is not None and not isinstance(clause, bool):
            count_base = count_base.where(clause)
    return count_base
