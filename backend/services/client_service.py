"""客户管理服务（底座①）

职责：查重→创建→关联顾问→画像初稿
"""
from __future__ import annotations

import difflib
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Client, ClientContact, Job, Application
from backend.db.models import MemoryAtom
from backend.infra.exceptions import NotFoundError, DuplicateError
from backend.schemas.common import PageResult, scope_clause, resolve_sort, write_memory_atom
from backend.schemas.client import (
    ClientCreate, ClientUpdate, ClientOut, ClientDetail,
    ClientContactCreate, ClientContactUpdate, ClientContactOut,
    ClientListQuery, ClientDuplicateRequest, ClientDuplicateResult,
    ClientDuplicateMatch, ClientProfileResult, ClientProfileRequest,
    ClientBriefing,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)


async def create_client(
    db: AsyncSession,
    payload: ClientCreate,
    *,
    user_id: int,
    actor_type: str = "human",
    ip: str | None = None,
) -> ClientOut:
    # 创建时只拦截完全同名（模糊相似交给 check-duplicate 接口提示，不阻断创建）
    dup_stmt = select(Client).where(Client.name == payload.name, Client.is_deleted == False)
    if (await db.execute(dup_stmt)).scalars().first() is not None:
        raise DuplicateError("Client", "name", payload.name)

    cl = Client(
        name=payload.name,
        industry=payload.industry,
        scale=payload.scale,
        city=payload.city,
        address=payload.address,
        website=payload.website,
        description=payload.description,
        status=payload.status,
        owner_id=user_id,
        profile_summary=payload.profile_summary,
        profile_tags=payload.profile_tags,
    )
    db.add(cl)
    await db.flush()

    for cc in payload.contacts or []:
        ct = ClientContact(
            client_id=cl.id,
            name=cc.name,
            title=cc.title,
            phone=cc.phone,
            email=cc.email,
            wechat=cc.wechat,
            is_primary=cc.is_primary,
            notes=cc.notes,
        )
        db.add(ct)

    await write_audit(db, user_id, "create", "client", cl.id, {"name": cl.name}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="client", entity_id=cl.id,
                            atom_type="action", content=f"创建客户「{cl.name}」",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, cl)


async def update_client(
    db: AsyncSession,
    client_id: int,
    payload: ClientUpdate,
    *,
    user_id: int,
    actor_type: str = "human",
    ip: str | None = None,
) -> ClientOut:
    cl = await _get(db, client_id)
    for k in ("name", "industry", "scale", "city", "address", "website",
              "description", "status", "profile_summary", "profile_tags", "owner_id"):
        v = getattr(payload, k, None)
        if v is not None:
            setattr(cl, k, v)
    if payload.contacts is not None:
        from sqlalchemy import delete as _delete
        await db.execute(_delete(ClientContact).where(ClientContact.client_id == client_id))
        for cc in payload.contacts:
            db.add(ClientContact(
                client_id=client_id, name=cc.name, title=cc.title, phone=cc.phone,
                email=cc.email, wechat=cc.wechat, is_primary=cc.is_primary, notes=cc.notes,
            ))
    await write_audit(db, user_id, "update", "client", client_id, {"name": cl.name}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="client", entity_id=client_id,
                            atom_type="action", content=f"更新客户「{cl.name}」",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, cl)


async def get_client(db: AsyncSession, client_id: int) -> ClientOut:
    return await _to_out(db, await _get(db, client_id))


async def get_client_detail(db: AsyncSession, client_id: int) -> ClientDetail:
    cl = await _get(db, client_id)
    out = await _to_detail(db, cl)
    return out


async def list_clients(
    db: AsyncSession,
    query: ClientListQuery,
    *,
    user_id: int,
    is_superuser: bool = False,
    data_scope: str = "all",
    owner_name_map: dict[int, str] | None = None,
) -> PageResult[ClientOut]:
    sc = scope_clause(Client, user_id=user_id, is_superuser=is_superuser, data_scope=data_scope)
    stmt = select(Client).where(Client.is_deleted == False)
    if query.status:
        stmt = stmt.where(Client.status == query.status)
    if query.industry:
        stmt = stmt.where(Client.industry == query.industry)
    if query.city:
        stmt = stmt.where(Client.city == query.city)
    if query.owner_id:
        stmt = stmt.where(Client.owner_id == query.owner_id)
    if query.only_mine and user_id:
        stmt = stmt.where(Client.owner_id == user_id)
    if query.keyword:
        kw = f"%{query.keyword}%"
        stmt = stmt.where(or_(Client.name.ilike(kw), Client.profile_summary.ilike(kw)))
    if sc is not None:
        stmt = stmt.where(sc)

    cnt_stmt = select(func.count(Client.id)).where(Client.is_deleted == False)
    cnt_stmt = _reapply(cnt_stmt, stmt, Client)

    order = resolve_sort(Client, query.sort_by, query.sort_order, default="updated_at")
    stmt = stmt.order_by(order).offset(query.offset).limit(query.limit)

    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()

    outs = []
    for cl in rows:
        o = await _to_out(db, cl)
        outs.append(o)
    return PageResult.build(outs, total, query.page, query.page_size)


async def delete_client(db: AsyncSession, client_id: int, *, user_id: int, ip: str | None = None) -> None:
    cl = await _get(db, client_id)
    cl.is_deleted = True
    cl.deleted_at = datetime.now(timezone.utc)
    await write_audit(db, user_id, "delete", "client", client_id, {"name": cl.name}, ip=ip)
    await write_memory_atom(db, entity_type="client", entity_id=client_id,
                            atom_type="action", content=f"删除客户「{cl.name}」",
                            source="human", source_actor_id=user_id)
    await db.flush()


async def check_duplicate(db: AsyncSession, req: ClientDuplicateRequest) -> ClientDuplicateResult:
    matches: list[ClientDuplicateMatch] = []
    # exact
    stmt = select(Client).where(Client.name == req.name, Client.is_deleted == False)
    exact = (await db.execute(stmt)).scalars().all()
    checked_ids: set[int] = set()
    for c in exact:
        checked_ids.add(c.id)
        matches.append(ClientDuplicateMatch(id=c.id, name=c.name, industry=c.industry,
                                             city=c.city, status=c.status or "active",
                                             similarity=1.0, matched_on=["exact"]))
    # fuzzy
    stmt2 = select(Client).where(Client.is_deleted == False)
    all_clients = (await db.execute(stmt2)).scalars().all()
    for c in all_clients:
        if c.id in checked_ids or not c.name:
            continue
        ratio = difflib.SequenceMatcher(None, req.name.lower(), c.name.lower()).ratio()
        if ratio >= 0.75:
            matches.append(ClientDuplicateMatch(id=c.id, name=c.name, industry=c.industry or "",
                                                 city=c.city or "", status=c.status or "active",
                                                 similarity=round(ratio, 2), matched_on=["fuzzy"]))
    matches.sort(key=lambda m: -m.similarity)
    return ClientDuplicateResult(is_duplicate=len(matches) > 0, matches=matches[:5], checked_name=req.name)


async def generate_profile(
    db: AsyncSession, client_id: int, req: ClientProfileRequest | None = None,
) -> ClientProfileResult:
    cl = await _get(db, client_id)
    use_ai = True if req is None else req.use_ai
    persist = True if req is None else req.persist

    jobs = (await db.execute(select(Job).where(Job.client_id == client_id, Job.is_deleted == False))).scalars().all()
    apps = []
    for j in jobs:
        apps.extend((await db.execute(select(Application).where(Application.job_id == j.id))).scalars().all())
    hired = sum(1 for a in apps if (a.stage or "") in ("warranty", "completed", "onboarding"))
    cooperation: dict[str, Any] = {
        "total_jobs": len(jobs), "open_jobs": sum(1 for j in jobs if j.status == "open"),
        "total_applications": len(apps), "hired": hired,
    }
    summary = cl.profile_summary or f"{cl.name}，{cl.industry or '未知行业'}，{cl.city or '未知城市'}"
    tags: dict[str, Any] = dict(cl.profile_tags or {})
    risks: list[str] = []
    generated_by = "rule"

    if use_ai:
        try:
            from backend.ai.tasks import client_briefing_ai
            history = {
                "client": {"name": cl.name, "industry": cl.industry, "scale": cl.scale, "city": cl.city,
                           "description": cl.description},
                "jobs": [{"id": j.id, "title": j.title, "status": j.status, "city": j.city,
                          "salary_min": j.salary_min, "salary_max": j.salary_max, "headcount": j.headcount} for j in jobs],
                "cooperation": cooperation,
                "applications": [{"id": a.id, "job_id": a.job_id, "stage": a.stage, "match_score": a.match_score,
                                  "offered_salary": a.offered_salary} for a in apps[:50]],
            }
            ai = await client_briefing_ai(
                {"id": cl.id, "name": cl.name, "industry": cl.industry, "city": cl.city},
                [history],
            )
            if ai:
                generated_by = "ai"
                parts = [ai.get("industry"), ai.get("cooperation_history"), ai.get("suggested_approach")]
                ai_summary = "；".join(str(p) for p in parts if p)
                if ai_summary:
                    summary = ai_summary[:1000]
                risks = ai.get("risk_signals") if isinstance(ai.get("risk_signals"), list) else []
                tags["ai_briefing"] = ai
        except Exception as e:  # noqa: BLE001
            logger.warning("generate_profile: AI failed (%s)", e)

    result = ClientProfileResult(
        client_id=client_id,
        summary=summary,
        tags=tags,
        cooperation=cooperation,
        risks=risks,
        generated_by=generated_by,
        generated_at=datetime.now(timezone.utc),
    )
    if persist:
        cl.profile_summary = summary
        cl.profile_tags = tags
        await write_memory_atom(db, entity_type="client", entity_id=client_id,
                                atom_type="observation", content=f"客户画像：{summary}"[:2000],
                                tag_level="long_term",
                                source="ai" if generated_by == "ai" else "human",
                                structured_data={"tags": tags, "cooperation": cooperation, "risks": risks})
        await db.flush()
    return result


async def get_briefing(db: AsyncSession, client_id: int) -> ClientBriefing:
    cl = await _get(db, client_id)
    contact_rows = (await db.execute(
        select(ClientContact).where(ClientContact.client_id == cl.id)
    )).scalars().all()
    contacts = [ClientContactOut.model_validate(c) for c in contact_rows]
    primary = next((c for c in contacts if c.is_primary), contacts[0] if contacts else None)

    jobs = (await db.execute(select(Job).where(Job.client_id == client_id, Job.is_deleted == False))).scalars().all()
    briefs: list[Any] = []
    funnel: dict[str, int] = {}
    total_apps = 0
    hired = 0
    for j in jobs:
        cnt = (await db.execute(select(func.count(Application.id)).where(Application.job_id == j.id))).scalar() or 0
        briefs.append({
            "id": j.id, "title": j.title, "status": j.status or "open", "city": j.city,
            "headcount": j.headcount or 1, "salary_min": j.salary_min,
            "salary_max": j.salary_max, "application_count": int(cnt),
        })
        total_apps += int(cnt)
        apps = (await db.execute(select(Application).where(Application.job_id == j.id))).scalars().all()
        for a in apps:
            s = a.stage or "screening"
            funnel[s] = funnel.get(s, 0) + 1
            if s in ("warranty", "completed", "onboarding"):
                hired += 1
    open_jobs = [b for b in briefs if b["status"] == "open"]
    job_history = [b for b in briefs if b["status"] != "open"]

    from backend.services.memory_service import aggregate_client_profile, aggregate_salary_ranges
    mem_view = await aggregate_client_profile(db, client_id)
    memories = [{"content": x.get("content"), "type": x.get("type"), "at": x.get("at")}
                for x in mem_view.get("recent_events", [])][:10]
    salary_bands = await aggregate_salary_ranges(db)

    risks: list[str] = []
    suggestions: list[str] = []
    if cl.profile_tags and isinstance(cl.profile_tags.get("ai_briefing"), dict):
        ai_b = cl.profile_tags["ai_briefing"]
        if isinstance(ai_b.get("risk_signals"), list):
            risks = [str(x) for x in ai_b["risk_signals"]]
        if ai_b.get("suggested_approach"):
            suggestions = [str(ai_b["suggested_approach"])]
    if not suggestions:
        suggestions = [f"客户当前有 {len(open_jobs)} 个在招岗位，{total_apps} 个推荐在流程中",
                       "可建议生成新一期客户画像，见面前确认薪资预算与岗位优先级"]

    return ClientBriefing(
        client_id=client_id,
        client_name=cl.name,
        industry=cl.industry,
        scale=cl.scale,
        city=cl.city,
        status=cl.status or "active",
        profile_summary=cl.profile_summary,
        primary_contact=primary,
        contacts=contacts,
        cooperation={"total_jobs": len(jobs), "open_jobs": len(open_jobs),
                     "total_applications": total_apps, "hired": hired},
        open_jobs=open_jobs,
        job_history=job_history,
        funnel=funnel,
        salary_bands=salary_bands,
        channel_effect=[],
        risks=risks,
        memories=memories,
        suggestions=suggestions,
        generated_at=datetime.now(timezone.utc),
    )


# ─── helpers ─────────────────────────────────────────────
async def _get(db: AsyncSession, client_id: int) -> Client:
    stmt = select(Client).where(Client.id == client_id, Client.is_deleted == False)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if not row:
        raise NotFoundError("客户", client_id)
    return row


async def _to_out(db: AsyncSession, cl: Client) -> ClientOut:
    jobs = (await db.execute(
        select(Job).where(Job.client_id == cl.id, Job.is_deleted == False)
    )).scalars().all()
    job_ids = [j.id for j in jobs]
    app_count = 0
    if job_ids:
        app_count = int((await db.execute(
            select(func.count(Application.id)).where(Application.job_id.in_(job_ids))
        )).scalar() or 0)
    contact_count = int((await db.execute(
        select(func.count(ClientContact.id)).where(ClientContact.client_id == cl.id)
    )).scalar() or 0)
    owner_name = None
    if cl.owner_id:
        from backend.db.models import User
        owner = await db.get(User, cl.owner_id)
        if owner:
            owner_name = owner.display_name or owner.username
    return ClientOut(
        id=cl.id, name=cl.name, industry=cl.industry, scale=cl.scale, city=cl.city,
        address=cl.address, website=cl.website, description=cl.description,
        status=cl.status or "active", owner_id=cl.owner_id, owner_name=owner_name,
        profile_summary=cl.profile_summary, profile_tags=cl.profile_tags,
        created_at=cl.created_at, updated_at=cl.updated_at,
        job_count=len(jobs),
        open_job_count=sum(1 for j in jobs if j.status == "open"),
        application_count=app_count,
        contact_count=contact_count,
    )


async def _to_detail(db: AsyncSession, cl: Client) -> ClientDetail:
    contact_rows = (await db.execute(
        select(ClientContact).where(ClientContact.client_id == cl.id)
    )).scalars().all()
    contacts = [ClientContactOut.model_validate(c) for c in contact_rows]
    jobs = (await db.execute(select(Job).where(Job.client_id == cl.id, Job.is_deleted == False))).scalars().all()
    job_briefs = []
    for j in jobs:
        cnt = (await db.execute(select(func.count(Application.id)).where(Application.job_id == j.id))).scalar() or 0
        job_briefs.append({
            "id": j.id, "title": j.title, "status": j.status or "open", "city": j.city,
            "headcount": j.headcount or 1, "salary_min": j.salary_min,
            "salary_max": j.salary_max, "application_count": int(cnt),
        })
    owner_name = None
    if cl.owner_id:
        from backend.db.models import User
        owner = await db.get(User, cl.owner_id)
        if owner:
            owner_name = owner.display_name or owner.username
    app_total = sum(int(jb.get("application_count") or 0) for jb in job_briefs)
    return ClientDetail(
        id=cl.id, name=cl.name, industry=cl.industry, scale=cl.scale,
        city=cl.city, address=cl.address, website=cl.website,
        description=cl.description, status=cl.status or "active",
        owner_id=cl.owner_id, profile_summary=cl.profile_summary,
        profile_tags=cl.profile_tags,
        created_at=cl.created_at, updated_at=cl.updated_at,
        contacts=contacts, jobs=job_briefs,
        owner_name=owner_name,
        job_count=len(jobs),
        open_job_count=sum(1 for j in jobs if j.status == "open"),
        application_count=app_total,
        contact_count=len(contacts),
    )


def _reapply(count_base: Any, filter_stmt: Any, model: Any) -> Any:
    from sqlalchemy import select as _select
    if not hasattr(filter_stmt, "whereclause"):
        return count_base
    for clause in filter_stmt.whereclause.operands if hasattr(filter_stmt.whereclause, "operands") else [filter_stmt.whereclause]:
        if clause is not None and not isinstance(clause, bool):
            count_base = count_base.where(clause)
    return count_base
