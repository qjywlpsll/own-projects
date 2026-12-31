"""ORION 底座 AI 能力层（v1）

主控 AI（猎户座）只看到这里的「能力清单」，通过 tool call 给对应底座 AI 派活；
每个能力 = 一个底座 AI 执行器，只处理自己领域的事，返回结构化结果 / 错误原因。
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_TERMINAL = ["completed", "failed", "withdrawn"]


def _days_since(dt: datetime | None) -> int:
    if dt is None:
        return 0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, (datetime.now(timezone.utc) - dt).days)


def _err(message: str, hint: str | None = None, code: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "error": message}
    if hint:
        out["hint"] = hint
    if code:
        out["code"] = code
    return out


def _fmt_dt(dt: Any) -> str:
    if not dt:
        return ""
    try:
        if hasattr(dt, "strftime"):
            return dt.strftime("%m-%d %H:%M")
        s = str(dt)
        return s[:16].replace("T", " ")
    except Exception:  # noqa: BLE001
        return str(dt)[:16]


async def _resolve_client_args(db: AsyncSession, args: dict):
    """按 client_id 或 client_name 找客户；没传返回 (None, False)。找不到返回 (None, True) 表示明确指定了但没找到。"""
    from backend.db.models import Client

    cid = args.get("client_id")
    if cid not in (None, ""):
        try:
            cl = await db.get(Client, int(cid))
        except Exception:  # noqa: BLE001
            cl = None
        if cl and not cl.is_deleted:
            return cl, False
        return None, True
    name = str(args.get("client_name") or "").strip()
    if name:
        rows = (await db.execute(
            select(Client).where(Client.name == name, Client.is_deleted == False)
        )).scalars().all()
        if not rows:
            rows = (await db.execute(
                select(Client).where(Client.name.like(f"%{name}%"), Client.is_deleted == False).limit(2)
            )).scalars().all()
        if len(rows) == 1:
            return rows[0], False
        if len(rows) > 1:
            # 多个匹配：取最长匹配（更精确的那个），保持稳定
            rows.sort(key=lambda c: -len(c.name or ""))
            return rows[0], False
        return None, True
    return None, False


# ═══════════════════════════════════════════════════════════
#  客户底座 AI
# ═══════════════════════════════════════════════════════════
async def _client_create(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Client
    from backend.schemas.client import ClientContactCreate, ClientCreate, ClientProfileRequest
    from backend.services.client_service import create_client, generate_profile

    name = str(args.get("name") or "").strip()
    if not name:
        return _err("缺少客户名称。请先告诉我客户叫什么。", "例如：客户叫「成都云栈科技」")
    existing = (await db.execute(
        select(Client).where(Client.name == name, Client.is_deleted == False)
    )).scalars().first()
    if existing:
        return {
            "ok": True, "existing": True, "client_id": existing.id, "name": existing.name,
            "summary": f"客户「{existing.name}」已经建过档（#{existing.id}），我直接沿用它。",
            "card": {"type": "client", "id": existing.id, "title": existing.name,
                     "subtitle": existing.industry or "已存在客户"},
        }
    contacts = []
    if args.get("contact_name") or args.get("contact_phone") or args.get("contact_email"):
        contacts.append(ClientContactCreate(
            name=str(args.get("contact_name") or "联系人"), phone=args.get("contact_phone"),
            email=args.get("contact_email"), is_primary=True,
        ))
    payload = ClientCreate(
        name=name, industry=args.get("industry"), city=args.get("city"),
        scale=args.get("scale"), description=args.get("description"), contacts=contacts,
    )
    cl = await create_client(db, payload, user_id=user_id, actor_type="ai_master")
    summary_text = cl.profile_summary or ""
    try:
        prof = await generate_profile(db, cl.id, ClientProfileRequest(use_ai=True, persist=True))
        summary_text = prof.summary or summary_text
    except Exception as e:  # noqa: BLE001
        logger.warning("client_create: profile failed: %s", e)
    summary = f"已建客户档案 #{cl.id}「{cl.name}」" + (f"；画像：{summary_text[:160]}" if summary_text else "")
    return {
        "ok": True, "existing": False, "client_id": cl.id, "name": cl.name,
        "profile_summary": summary_text[:500], "summary": summary,
        "card": {"type": "client", "id": cl.id, "title": cl.name,
                 "subtitle": (cl.industry or "新客户") + (f" · {cl.city}" if cl.city else "")},
    }


async def _client_list(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Application, Client, Job

    kw = str(args.get("keyword") or "").strip()
    q = select(Client).where(Client.is_deleted == False)
    if kw:
        q = q.where(Client.name.like(f"%{kw}%"))
    rows = (await db.execute(q.order_by(desc(Client.updated_at)).limit(10))).scalars().all()
    clients = []
    for c in rows:
        jobs = (await db.execute(
            select(Job).where(Job.client_id == c.id, Job.is_deleted == False)
        )).scalars().all()
        open_jobs = sum(1 for j in jobs if j.status == "open")
        job_ids = [j.id for j in jobs]
        active_apps = 0
        if job_ids:
            active_apps = int((await db.execute(
                select(func.count(Application.id)).where(
                    Application.job_id.in_(job_ids), Application.status == "active",
                    Application.stage.notin_(_TERMINAL),
                )
            )).scalar() or 0)
        clients.append({"client_id": c.id, "name": c.name, "industry": c.industry, "city": c.city,
                        "open_jobs": open_jobs, "total_jobs": len(jobs), "active_applications": active_apps})
    summary = f"找到 {len(rows)} 个客户" + (("：" + "、".join(f"#{c['client_id']} {c['name']}" for c in clients[:6])) if rows else "")
    return {"ok": True, "clients": clients, "count": len(clients), "summary": summary}


# ═══════════════════════════════════════════════════════════
#  岗位底座 AI
# ═══════════════════════════════════════════════════════════
async def _job_create_from_jd(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Client
    from backend.schemas.job import JDParseRequest, JDSaveRequest, JobCreate
    from backend.services.job_service import create_job, parse_jd, save_parse_result

    jd_text = str(args.get("jd_text") or "").strip()
    if len(jd_text) < 10:
        return _err("JD / 需求描述太短，我没法拆。请把 JD 原文贴给我，或者把岗位要求说详细一点。")
    client = None
    if args.get("client_id"):
        try:
            client = await db.get(Client, int(args["client_id"]))
        except Exception:  # noqa: BLE001
            client = None
    elif args.get("client_name"):
        cn = str(args["client_name"]).strip()
        client = (await db.execute(
            select(Client).where(Client.name == cn, Client.is_deleted == False)
        )).scalars().first()
        if not client:
            client = (await db.execute(
                select(Client).where(Client.name.like(f"%{cn}%"), Client.is_deleted == False).limit(1)
            )).scalars().first()
    if not client or getattr(client, "is_deleted", False):
        return _err("找不到对应客户，我不会自己猜一个客户挂上去。先把客户全名告诉我，或让我先建客户档案。",
                    "可以让我先查客户：client_list")
    title = str(args.get("title") or "").strip() or "待定岗位"
    payload = JobCreate(
        client_id=client.id, title=title, department=args.get("department"),
        city=args.get("city"), headcount=int(args.get("headcount") or 1), status="open",
        salary_min=args.get("salary_min"), salary_max=args.get("salary_max"),
        salary_months=args.get("salary_months"), jd_raw=jd_text,
    )
    job = await create_job(db, payload, user_id=user_id, actor_type="ai_master")
    parsed = await parse_jd(db, JDParseRequest(
        jd_text=jd_text, title=args.get("title") or None, job_id=job.id, use_ai=True,
    ))
    saved = await save_parse_result(db, JDSaveRequest(
        job_id=job.id, parsed=parsed, overwrite_requirements=True,
        update_profile=True, index_vectors=True,
    ), user_id=user_id)
    title_final = saved.title or title
    hard = list(parsed.hard_requirements or [])
    soft = list(parsed.soft_requirements or [])
    risks = list(parsed.risk_points or [])
    must_ask = list(parsed.must_ask or [])
    summary_text = parsed.summary or ""
    summary = (f"岗位 #{saved.id}「{title_final}」已建好。AI 拆出 {len(hard)} 条硬性要求、{len(soft)} 条软性要求、"
               f"{len(risks)} 个风险点" + ("（规则模式，AI 不稳定时可先看）" if parsed.generated_by != "ai" else "") + "。")
    return {
        "ok": True, "job_id": saved.id, "title": title_final, "client_id": client.id, "client_name": client.name,
        "profile_summary": summary_text[:500], "hard_requirements": hard[:8], "soft_requirements": soft[:6],
        "risk_points": risks[:5], "must_ask": must_ask[:5],
        "requirements_count": len(saved.requirements or []), "generated_by": parsed.generated_by,
        "summary": summary,
        "card": {"type": "job", "id": saved.id, "title": title_final,
                 "subtitle": f"{client.name} · " + (summary_text[:40] if summary_text else "岗位画像已保存")},
        "hint_next": "画像已落库。可以继续：让匹配底座搜人（candidate_search），或让用户先看画像。",
    }


async def _job_list(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Client, Job

    q = select(Job).where(Job.is_deleted == False)
    if args.get("client_id"):
        q = q.where(Job.client_id == int(args["client_id"]))
    rows = (await db.execute(q.order_by(desc(Job.updated_at)).limit(10))).scalars().all()
    jobs = []
    for j in rows:
        cl = await db.get(Client, j.client_id) if j.client_id else None
        jobs.append({"job_id": j.id, "title": j.title, "client_name": cl.name if cl else None,
                     "city": j.city, "status": j.status, "headcount": j.headcount})
    summary = f"找到 {len(jobs)} 个岗位" + (("：" + "、".join(f"#{j['job_id']} {j['title']}" for j in jobs[:6])) if jobs else "")
    return {"ok": True, "jobs": jobs, "count": len(jobs), "summary": summary}


# ═══════════════════════════════════════════════════════════
#  人才底座 AI
# ═══════════════════════════════════════════════════════════
async def _candidate_add_from_text(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.schemas.candidate import ResumeUploadOptions
    from backend.services.candidate_service import upload_resume

    text = str(args.get("resume_text") or "").strip()
    if len(text) < 20:
        return _err("简历内容太短，至少给我一段完整的简历文本（姓名/年限/技能/经历）。")
    name = (str(args.get("name") or "").strip() or None)
    source = str(args.get("source_channel") or "主控AI录入")
    opts = ResumeUploadOptions(name=name, source_channel=source, auto_tag=True, index_vectors=True, use_ai=True)
    fname = f"{(name or '对话录入')}_{int(time.time())}.txt"
    up = await upload_resume(db, text.encode("utf-8"), fname, "text/plain", opts,
                             user_id=user_id, actor_type="ai_master")
    parsed = up.parsed
    cname = (parsed.name if parsed and parsed.name else (name or f"候选人#{up.candidate_id}"))
    tags = [t.tag_value for t in (up.tags or [])][:12]
    skills = list(getattr(parsed, "skills", None) or [])[:8]
    summary = (f"{'已入库' if up.is_new_file else '简历已存在，沿用原档案'}：候选人 #{up.candidate_id}「{cname}」，"
               f"{(parsed.education if parsed and parsed.education else '学历未知')} / "
               f"{(parsed.years_experience if parsed and parsed.years_experience is not None else '?')} 年经验，"
               f"标签 {len(up.tags or [])} 个，向量 {'已入库' if up.vector_status == 'done' else up.vector_status}。")
    return {
        "ok": True, "candidate_id": up.candidate_id, "name": cname,
        "education": parsed.education if parsed else None,
        "years_experience": parsed.years_experience if parsed else None,
        "expected_salary": parsed.expected_salary if parsed else None,
        "skills": skills, "tags": tags, "vector_status": up.vector_status,
        "is_new_file": up.is_new_file, "summary": summary,
        "card": {"type": "candidate", "id": up.candidate_id, "title": cname,
                 "subtitle": f"{parsed.education if parsed and parsed.education else ''} · {len(up.tags or [])} 个标签".strip(" ·")},
    }


async def _candidate_search(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Job
    from backend.services.search_service import get_candidate_details, hybrid_search

    q = str(args.get("query") or "").strip()
    if not q:
        return _err("请给出要搜的人的样子（关键词/画像），比如「5 年以上 Java 后端 支付清结算 成都」。")
    try:
        limit = max(1, min(10, int(args.get("limit") or 5)))
    except Exception:  # noqa: BLE001
        limit = 5
    # ── 简历隔离：优先按 job_id 取岗位所属客户；也可以直接传 client_id ──
    purchased = 0
    scope_note = "未指定客户/岗位视角：只检索公共（自有）候选人，不包含任何客户购买的简历"
    job_id = args.get("job_id")
    cid = args.get("client_id")
    try:
        cid_int = int(cid) if cid not in (None, "") else None
    except Exception:  # noqa: BLE001
        cid_int = None
    if job_id not in (None, ""):
        job = await db.get(Job, int(job_id))
        if not job or job.is_deleted:
            return _err(f"找不到岗位 #{job_id}，无法确定客户视角。", "先 job_list 查一下岗位。")
        if cid_int is not None and cid_int != job.client_id:
            return _err("传入的客户视角和岗位所属客户不一致，为避免跨客户数据泄露我停手了。",
                        "只传 job_id（由我按岗位自动取客户），或传正确的 client_id。")
        purchased = int(job.client_id or 0)
        scope_note = f"客户视角=岗位 #{job.id}「{job.title}」所属客户 #{purchased}（该客户购买 + 公共渠道）"
    elif cid_int is not None:
        purchased = cid_int
        scope_note = f"客户视角=客户 #{cid_int}（该客户购买 + 公共渠道）"
    merged = await hybrid_search(db, query_text=q, purchased_by_client_id=purchased, limit=limit)
    ids = [r["candidate_id"] for r in merged]
    details = await get_candidate_details(db, ids)
    results = []
    for r in merged:
        c = details.get(r["candidate_id"]) or {}
        results.append({
            "candidate_id": r["candidate_id"], "name": c.get("name") or f"候选人#{r['candidate_id']}",
            "score": round(float(r.get("score") or 0) * 100, 1), "sources": r.get("sources", []),
            "education": c.get("education"), "years_experience": c.get("years_experience"),
            "city": c.get("city"), "current_company": c.get("current_company"),
            "current_title": c.get("current_title"), "expected_salary": c.get("expected_salary"),
            "tags": [t["value"] for t in (c.get("tags") or [])][:8],
        })
    summary = f"在内部人才库检索到 {len(results)} 人" + (
        "：前几名是 " + "、".join(f"{x['name']}（{x['score']} 分）" for x in results[:3]) if results else "。"
    )
    return {
        "ok": True, "results": results, "count": len(results),
        "note": "来自内部人才库的语义+关键词+标签混合检索；未接外部招聘渠道；" + scope_note,
        "scope": {"client_id": purchased, "job_id": job_id},
        "summary": summary,
    }


# ═══════════════════════════════════════════════════════════
#  推荐流程底座 AI
# ═══════════════════════════════════════════════════════════
async def _application_create(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Candidate, Client, Job
    from backend.schemas.application import ApplicationCreate
    from backend.services.application_service import ai_match_application, create_application

    # 候选人：优先按姓名解析（名字比模型记 ID 稳）；同时传 ID 时核对一致性，防止建错单
    cand = None
    arg_cid = args.get("candidate_id")
    arg_cname = str(args.get("candidate_name") or "").strip()
    if arg_cname:
        rows = (await db.execute(
            select(Candidate).where(Candidate.name == arg_cname, Candidate.is_deleted == False)
        )).scalars().all()
        if not rows:
            return _err(f"人才库里找不到候选人「{arg_cname}」。", "先用 candidate_search 搜一下名字，或核对姓名是否写对。")
        if len(rows) > 1:
            return _err(f"有 {len(rows)} 位候选人都叫「{arg_cname}」，我不能乱挑，请告诉我 candidate_id。",
                        "候选人 ID：" + "、".join(f"#{r.id}" for r in rows[:5]))
        cand = rows[0]
        if arg_cid not in (None, "") and int(arg_cid) != cand.id:
            return _err(f"名字「{arg_cname}」对应 candidate_id=#{cand.id}，和传进来的 candidate_id=#{arg_cid} 不一致；为避免建错单我停手了。",
                        "只传 candidate_name 或传正确 ID 即可。")
    elif arg_cid not in (None, ""):
        cand = await db.get(Candidate, int(arg_cid))
    if not cand or cand.is_deleted:
        return _err("需要候选人（candidate_name 优先；或正确的 candidate_id）。",
                    "我不接受猜的 ID；请传姓名 candidate_name。")

    # 岗位：优先用 job_id；没有则按岗位名（可带 client_name）解析；同样核对一致性
    job = None
    arg_jid = args.get("job_id")
    arg_jtitle = str(args.get("job_title") or "").strip()
    arg_client = str(args.get("client_name") or "").strip()
    if arg_jid not in (None, ""):
        job = await db.get(Job, int(arg_jid))
        if not job or job.is_deleted:
            return _err(f"找不到岗位 #{arg_jid}。")
        if arg_jtitle and arg_jtitle not in (job.title or ""):
            return _err(f"岗位 #{arg_jid} 的标题是「{job.title}」，和「{arg_jtitle}」对不上；为避免建错单我停手了。",
                        "告诉我正确的 job_title 与 client_name，或只传 job_title 让我解析。")
    elif arg_jtitle:
        q = select(Job).where(Job.title.like(f"%{arg_jtitle}%"), Job.is_deleted == False)
        rows = (await db.execute(q)).scalars().all()
        if arg_client:
            filtered = []
            for j in rows:
                cl = await db.get(Client, j.client_id) if j.client_id else None
                if cl and arg_client in (cl.name or ""):
                    filtered.append(j)
            if filtered:
                rows = filtered
        if not rows:
            return _err(f"找不到岗位「{arg_jtitle}」" + (f"（{arg_client}）" if arg_client else "") + "。", "先用 job_list 查一下岗位名。")
        if len(rows) > 1:
            return _err(f"有 {len(rows)} 个岗位匹配「{arg_jtitle}」，我不能乱挑，请给我 job_id。",
                        "岗位：" + "、".join(f"#{j.id} {j.title}" for j in rows[:5]))
        job = rows[0]
    if not job or job.is_deleted:
        return _err("需要岗位（job_title + client_name 优先；或 job_id）。", "不知道岗位时先用 job_list 查。")
    cid, jid = cand.id, job.id
    try:
        app = await create_application(db, ApplicationCreate(
            candidate_id=cid, job_id=jid, stage="screening",
            expected_salary=args.get("expected_salary") or cand.expected_salary,
            notes=args.get("notes"), match_reason=args.get("match_reason") or None,
        ), user_id=user_id, actor_type="ai_master")
    except Exception as e:  # noqa: BLE001
        from backend.infra.exceptions import OrionError
        if isinstance(e, OrionError):
            hint = None
            if e.code == "INVALID_STATE":
                hint = "可能是简历归属客户与岗位客户不一致（简历隔离），换个候选人，或先确认岗位/客户。"
            return _err(e.message, hint, e.code)
        raise
    score = app.match_score
    reason = app.match_reason
    try:
        matched = await ai_match_application(db, app.id, user_id=user_id)
        score = matched.match_score if matched.match_score is not None else score
        reason = matched.match_reason or reason
    except Exception as e:  # noqa: BLE001
        logger.warning("application_create: ai match failed: %s", e)
    summary = (f"已把 「{cand.name}」 加入 「{job.title}」 的推荐短名单（单子 #{app.id}，阶段：简历筛选）"
               + (f"；AI 匹配 {round(float(score))} 分：{(reason or '')[:120]}" if score is not None else ""))
    return {
        "ok": True, "application_id": app.id, "candidate_id": cid, "candidate_name": cand.name,
        "job_id": jid, "job_title": job.title, "stage": "screening", "stage_name": "简历筛选",
        "match_score": score, "match_reason": (reason or "")[:600],
        "summary": summary,
        "card": {"type": "application", "id": app.id, "title": f"{cand.name} → {job.title}",
                 "subtitle": f"推荐单 #{app.id} · 简历筛选" + (f" · {round(float(score))} 分" if score is not None else "")},
    }


async def _progress_query(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Application, ApplicationEvent, Candidate, Client, Job
    from backend.schemas.application import STAGE_NAMES
    from backend.services.application_service import next_stages

    kw = str(args.get("keyword") or "").strip().lower()
    stmt = (
        select(Application, Candidate, Job, Client)
        .join(Candidate, Application.candidate_id == Candidate.id)
        .join(Job, Application.job_id == Job.id)
        .outerjoin(Client, Job.client_id == Client.id)
    )
    rows = (await db.execute(stmt)).all()
    items: list[dict] = []
    for app, cand, job, client in rows:
        if kw:
            hay = " ".join([str(cand.name or ""), str(job.title or ""), str(client.name if client else ""), f"#{app.id}"]).lower()
            if kw not in hay:
                continue
        evt = (await db.execute(
            select(ApplicationEvent).where(ApplicationEvent.application_id == app.id)
            .order_by(desc(ApplicationEvent.created_at)).limit(1)
        )).scalars().first()
        items.append({
            "application_id": app.id, "candidate_id": cand.id, "candidate_name": cand.name,
            "job_id": job.id, "job_title": job.title, "client_name": client.name if client else None,
            "stage": app.stage, "stage_name": STAGE_NAMES.get(app.stage or "", app.stage or ""),
            "status": app.status or "active", "priority": app.priority or 0,
            "match_score": app.match_score, "days_in_stage": _days_since(app.updated_at),
            "next_stages": next_stages(app.stage or "screening"),
            "latest_event": (evt.content if evt else None),
            "terminal": (app.stage in _TERMINAL),
        })
    items.sort(key=lambda x: (x["terminal"], -x["days_in_stage"], -(x["priority"] or 0)))
    items = items[:8]
    if kw and not items:
        summary = f"没有找到和「{args.get('keyword')}」相关的单子。"
    else:
        summary = f"查到 {len(items)} 张单" + (("：" + "；".join(
            f"{x['candidate_name']} → {x['job_title']}：{x['stage_name']}（停留 {x['days_in_stage']} 天）" for x in items[:4]
        )) if items else "。")
    return {"ok": True, "items": items, "count": len(items), "summary": summary}


async def _application_detail(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.services.application_service import get_application_detail

    try:
        aid = int(args.get("application_id") or 0)
    except Exception:  # noqa: BLE001
        aid = 0
    if not aid:
        return _err("需要 application_id（可以先 progress_query 按名字查到单子 ID）。")
    d = await get_application_detail(db, aid)
    events = [{"type": e.event_type, "content": (e.content or "")[:240], "at": str(e.created_at)} for e in (d.events or [])[:6]]
    summary = (f"{d.candidate_name} → {d.job_title}：{d.stage_name}（{d.status}）；"
               f"面试 {len(d.interviews or [])} 场，Offer {len(d.offers or [])} 个，质保{'有' if d.has_warranty else '无'}。")
    if d.match_reason:
        summary += f" 匹配理由：{d.match_reason[:160]}"
    return {
        "ok": True, "application_id": aid, "candidate_name": d.candidate_name, "job_title": d.job_title,
        "client_name": d.client_name, "stage": d.stage, "stage_name": d.stage_name,
        "status": d.status, "priority": d.priority, "next_stages": d.next_stages,
        "match_score": d.match_score, "match_reason": (d.match_reason or "")[:400],
        "interviews": len(d.interviews or []), "offers": len(d.offers or []),
        "has_warranty": d.has_warranty, "recent_events": events, "summary": summary,
        "card": {"type": "application", "id": aid, "title": f"{d.candidate_name} → {d.job_title}",
                 "subtitle": f"推荐单 #{aid} · {d.stage_name}"},
    }


# ═══════════════════════════════════════════════════════════
#  客户视角查询：客户进展 / 约面 / Offer（读）
# ═══════════════════════════════════════════════════════════
_STAGE_TONE = {
    "screening": "slate", "intent_confirmed": "blue", "recommended": "cyan",
    "interview_scheduled": "purple", "interviewing": "purple", "interview_passed": "green",
    "offer_pending": "amber", "offer_sent": "amber", "offer_accepted": "green",
    "onboarding": "cyan", "warranty": "blue", "completed": "green",
    "failed": "red", "withdrawn": "slate",
}
_INTERVIEW_RESULT = {
    "scheduled": ("待面试", "amber"), "started": ("面试中", "purple"),
    "completed": ("已完成", "green"), "cancelled": ("已取消", "slate"),
    "no_show": ("未到场", "red"), "passed": ("通过", "green"), "failed": ("未通过", "red"),
}
_OFFER_STATUS = {
    "draft": "草稿", "sent": "已发送", "accepted": "已接受", "rejected": "已拒绝",
    "withdrawn": "已撤回", "expired": "已过期", "negotiating": "谈判中", "modified": "已修改",
}
_OFFER_TONE = {
    "draft": "slate", "sent": "blue", "accepted": "green", "rejected": "red",
    "withdrawn": "slate", "expired": "slate", "negotiating": "amber", "modified": "amber",
}


async def _client_progress(db: AsyncSession, user_id: int, args: dict) -> dict:
    """某客户的整体进展（在招岗位/推荐人数/推进中/阶段分布/面试场次）；不传客户则汇总全部客户。"""
    from backend.db.models import Application, Candidate, Client, Interview, Job
    from backend.schemas.application import STAGE_NAMES

    cl, missing = await _resolve_client_args(db, args)
    if missing:
        return _err("没找到这个客户。", "先 client_list 查一下客户全名。")
    if cl is None:
        rows = (await db.execute(
            select(Client).where(Client.is_deleted == False).order_by(desc(Client.updated_at)).limit(10)
        )).scalars().all()
        items = []
        total_active = 0
        for c in rows:
            jobs = (await db.execute(select(Job).where(Job.client_id == c.id, Job.is_deleted == False))).scalars().all()
            job_ids = [j.id for j in jobs]
            act = 0
            if job_ids:
                act = int((await db.execute(select(func.count(Application.id)).where(
                    Application.job_id.in_(job_ids), Application.status == "active",
                    Application.stage.notin_(_TERMINAL)))).scalar() or 0)
            total_active += act
            items.append({
                "title": c.name,
                "subtitle": f"{c.industry or '未填行业'} · 在招 {sum(1 for j in jobs if j.status == 'open')} 个岗位 · 推进中 {act} 人",
                "badge": f"推进 {act}", "tone": "cyan" if act else "slate", "nav": "#/clients",
            })
        panel = {"type": "clients", "title": "服务客户", "subtitle": "以客户为单位 · 点击进客户页",
                 "stats": [{"label": "服务客户", "value": len(rows)}, {"label": "推进中", "value": total_active}], "items": items}
        summary = f"当前服务 {len(rows)} 个客户，合计推进中 {total_active} 人：" + "；".join(
            f"{c.name}（{it['badge']}）" for c, it in zip(rows, items))[:500]
        return {"ok": True, "panel": panel, "count": len(items), "clients": items, "summary": summary}

    jobs = (await db.execute(select(Job).where(Job.client_id == cl.id, Job.is_deleted == False))).scalars().all()
    open_jobs = sum(1 for j in jobs if j.status == "open")
    rows = (await db.execute(
        select(Application, Candidate, Job)
        .join(Candidate, Application.candidate_id == Candidate.id)
        .join(Job, Application.job_id == Job.id)
        .where(Job.client_id == cl.id)
    )).all()
    active_cnt = 0
    stage_counts: dict[str, int] = {}
    items = []
    for app, cand, job in rows:
        stage = app.stage or "screening"
        stage_counts[stage] = stage_counts.get(stage, 0) + 1
        terminal = stage in _TERMINAL
        if not terminal and (app.status or "active") == "active":
            active_cnt += 1
        score = f"{round(float(app.match_score))} 分" if app.match_score is not None else "未评分"
        items.append({
            "title": f"{cand.name} → {job.title}",
            "subtitle": f"{STAGE_NAMES.get(stage, stage)} · 匹配 {score} · 停留 {_days_since(app.updated_at)} 天",
            "badge": STAGE_NAMES.get(stage, stage), "tone": _STAGE_TONE.get(stage, "slate"),
            "nav": "#/board", "_terminal": terminal,
        })
    items.sort(key=lambda x: (bool(x.get("_terminal")), x["subtitle"]))
    for it in items:
        it.pop("_terminal", None)
    interview_rows = (await db.execute(
        select(Interview.id).join(Application, Interview.application_id == Application.id)
        .join(Job, Application.job_id == Job.id).where(Job.client_id == cl.id)
    )).all()
    interview_cnt = len({r[0] for r in interview_rows})
    stage_text = "、".join(f"{STAGE_NAMES.get(k, k)} {v}" for k, v in sorted(stage_counts.items(), key=lambda kv: -kv[1])) or "暂无推荐"
    panel = {
        "type": "client_progress", "title": f"客户进展 · {cl.name}",
        "subtitle": f"{cl.industry or '未填行业'}{(' · ' + cl.city) if cl.city else ''} · 在招 {open_jobs} 个岗位",
        "stats": [{"label": "在招岗位", "value": open_jobs}, {"label": "推荐总数", "value": len(rows)},
                  {"label": "推进中", "value": active_cnt}, {"label": "面试场次", "value": interview_cnt}],
        "items": items[:12],
    }
    summary = (f"{cl.name}：在招 {open_jobs} 个岗位，累计推荐 {len(rows)} 人，推进中 {active_cnt} 人；"
               f"各阶段：{stage_text}；面试共 {interview_cnt} 场。")
    return {"ok": True, "panel": panel, "count": len(rows), "stage_counts": stage_counts, "summary": summary}


async def _interview_list(db: AsyncSession, user_id: int, args: dict) -> dict:
    """约面名单与结果：谁约了面、哪一轮、面试官、时间、通过/未通过/待面 + 分数与顾虑。"""
    from backend.db.models import Application, Candidate, Client, Interview, Job

    cl, missing = await _resolve_client_args(db, args)
    if missing:
        return _err("没找到这个客户。", "先 client_list 查一下客户全名。")
    kw = str(args.get("keyword") or "").strip().lower()
    stmt = (
        select(Interview, Application, Candidate, Job, Client)
        .join(Application, Interview.application_id == Application.id)
        .join(Candidate, Application.candidate_id == Candidate.id)
        .join(Job, Application.job_id == Job.id)
        .outerjoin(Client, Job.client_id == Client.id)
    )
    if cl is not None:
        stmt = stmt.where(Job.client_id == cl.id)
    rows = (await db.execute(stmt.order_by(desc(Interview.created_at)))).all()
    items: list[dict] = []
    cand_ids: set[int] = set()
    passed = failed = pending = other = 0
    for iv, app, cand, job, client in rows:
        if kw and not any(kw in str(x or "").lower() for x in (
                cand.name, job.title, client.name if client else "", iv.interviewer_name)):
            continue
        fb = iv.feedback if isinstance(iv.feedback, dict) else {}
        scores = fb.get("scores") if isinstance(fb.get("scores"), dict) else {}
        vals = [v for v in scores.values() if isinstance(v, (int, float))]
        avg = round(sum(vals) / len(vals), 2) if vals else None
        overall = fb.get("overall") or ""
        st = iv.status or "scheduled"
        label, tone = _INTERVIEW_RESULT.get(st, (st, "slate"))
        if st == "passed" or (st == "completed" and overall in ("pass", "strong_pass", "weak_pass")):
            passed += 1
        elif st == "failed" or (st == "completed" and overall == "fail"):
            failed += 1
        elif st in ("scheduled", "started"):
            pending += 1
        else:
            other += 1
        cand_ids.add(cand.id)
        sub = f"{job.title} · {client.name if client else ''} · 面试官 {iv.interviewer_name or '待定'} · {_fmt_dt(iv.scheduled_at)}"
        if avg is not None:
            sub += f" · 均分 {avg}"
        concerns = fb.get("concerns")
        if isinstance(concerns, list) and concerns:
            sub += f" · 顾虑：{'；'.join(str(x) for x in concerns[:2])[:60]}"
        items.append({"title": f"{cand.name} · 第 {iv.round_num or 1} 轮", "subtitle": sub,
                      "badge": label, "tone": tone, "nav": "#/board"})
    stats = [{"label": "约面候选人", "value": len(cand_ids)}, {"label": "面试场次", "value": len(items)},
             {"label": "通过", "value": passed}, {"label": "未通过", "value": failed},
             {"label": "待面/进行中", "value": pending}]
    if other:
        stats.append({"label": "其他", "value": other})
    scope_name = cl.name if cl is not None else "全部客户"
    panel = {"type": "interviews", "title": f"约面 · {scope_name}", "subtitle": "含面试轮次与结果",
             "stats": stats, "items": items[:12]}
    summary = (f"{scope_name}：{len(cand_ids)} 位候选人约面（{len(items)} 场面试）：通过 {passed}、未通过 {failed}、待面/进行中 {pending}"
               + (f"、其他 {other}" if other else "") + "。") if items else f"{scope_name}：暂无约面记录。"
    return {"ok": True, "panel": panel, "summary": summary,
            "candidate_count": len(cand_ids), "interview_count": len(items), "items": items}


async def _offer_list(db: AsyncSession, user_id: int, args: dict) -> dict:
    """Offer 名单与状态（按客户过滤）：薪资、状态（草稿/已发送/已接受/已拒绝…）。"""
    from backend.db.models import Application, Candidate, Client, Job, Offer

    cl, missing = await _resolve_client_args(db, args)
    if missing:
        return _err("没找到这个客户。", "先 client_list 查一下客户全名。")
    st_filter = str(args.get("status") or "").strip().lower()
    kw = str(args.get("keyword") or "").strip().lower()
    stmt = (
        select(Offer, Application, Candidate, Job, Client)
        .join(Application, Offer.application_id == Application.id)
        .join(Candidate, Application.candidate_id == Candidate.id)
        .join(Job, Application.job_id == Job.id)
        .outerjoin(Client, Job.client_id == Client.id)
    )
    if cl is not None:
        stmt = stmt.where(Job.client_id == cl.id)
    rows = (await db.execute(stmt.order_by(desc(Offer.created_at)))).all()
    items: list[dict] = []
    counts = {"accepted": 0, "sent": 0, "rejected": 0, "withdrawn": 0, "draft": 0, "other": 0}
    accepted_names: list[str] = []
    for o, app, cand, job, client in rows:
        st = o.status or "draft"
        if st_filter and st != st_filter:
            continue
        if kw and not any(kw in str(x or "").lower() for x in (cand.name, job.title, client.name if client else "")):
            continue
        label = _OFFER_STATUS.get(st, st)
        tone = _OFFER_TONE.get(st, "slate")
        sal = (f"{o.salary_base / 1000:.0f}K × {o.salary_months or 12} 薪" if o.salary_base else "薪资未填")
        items.append({"title": f"{cand.name} → {job.title}",
                      "subtitle": f"{sal} · {label} · {client.name if client else ''} · {_fmt_dt(o.created_at)}",
                      "badge": label, "tone": tone, "nav": "#/board"})
        if st == "accepted":
            counts["accepted"] += 1; accepted_names.append(cand.name)
        elif st == "sent":
            counts["sent"] += 1
        elif st == "rejected":
            counts["rejected"] += 1
        elif st == "withdrawn":
            counts["withdrawn"] += 1
        elif st == "draft":
            counts["draft"] += 1
        else:
            counts["other"] += 1
    total = len(items)
    stats = [{"label": "Offer 总数", "value": total}, {"label": "已接受", "value": counts["accepted"]},
             {"label": "已发送待回复", "value": counts["sent"]},
             {"label": "已拒绝/撤回", "value": counts["rejected"] + counts["withdrawn"]},
             {"label": "草稿", "value": counts["draft"]}]
    scope_name = cl.name if cl is not None else "全部客户"
    panel = {"type": "offers", "title": f"Offer · {scope_name}", "subtitle": "含薪资与当前状态",
             "stats": stats, "items": items[:12]}
    summary = (f"{scope_name} 共 {total} 个 Offer：已接受 {counts['accepted']} 个"
               + (f"（{'、'.join(accepted_names[:5])}）" if accepted_names else "")
               + f"，已发送待回复 {counts['sent']} 个，已拒绝/撤回 {counts['rejected'] + counts['withdrawn']} 个，"
               + f"草稿 {counts['draft']} 个。")
    return {"ok": True, "panel": panel, "summary": summary, "count": total, "counts": counts, "items": items}


# ═══════════════════════════════════════════════════════════
#  工作台 / 待办底座 AI
# ═══════════════════════════════════════════════════════════
async def _workbench_status(db: AsyncSession, user_id: int, args: dict) -> dict:
    from backend.db.models import Application, Client, Job, Warranty
    from backend.services.todo_service import generate_weekly_todos

    active_apps = (await db.execute(
        select(func.count(Application.id)).where(
            Application.status == "active", Application.stage.notin_(_TERMINAL)
        )
    )).scalar() or 0
    open_jobs = (await db.execute(
        select(func.count(Job.id)).where(Job.is_deleted == False, Job.status == "open")
    )).scalar() or 0
    active_clients = (await db.execute(
        select(func.count(Client.id)).where(Client.is_deleted == False, Client.status == "active")
    )).scalar() or 0
    need_attention = (await db.execute(
        select(func.count(Application.id)).where(
            (Application.priority >= 2) | (Application.status.in_(["blocked", "frozen"]))
        )
    )).scalar() or 0
    warranty_risks = (await db.execute(
        select(func.count(Warranty.id)).where(Warranty.risk_level.in_(["high", "critical"]))
    )).scalar() or 0
    weekly = await generate_weekly_todos(db)
    todos = []
    for t in (weekly.top_3 or []):
        d = t.model_dump()
        todos.append({
            "todo_id": d.get("id"), "title": d.get("title"), "category_label": d.get("category_label"),
            "priority_label": d.get("priority_label"), "stage_name": d.get("stage_name"),
            "urgency_score": d.get("urgency_score"), "description": d.get("description"),
        })
    groups = [{"category": g.category, "label": g.label, "count": g.count} for g in (weekly.groups or [])]
    top_text = "；".join(f"{x['category_label']}：{x['title']}（{x['priority_label']}）" for x in todos[:3])
    summary = (f"当前 {active_apps} 个活跃单子、{open_jobs} 个在招岗位、{active_clients} 个活跃客户；"
               f"待办 {weekly.total} 条" + (f"（最优先：{top_text}）" if top_text else "。"))
    return {
        "ok": True, "active_applications": int(active_apps), "open_jobs": int(open_jobs),
        "active_clients": int(active_clients), "need_attention": int(need_attention),
        "warranty_risks": int(warranty_risks), "todos_total": int(weekly.total or 0),
        "top_todos": todos, "todo_groups": groups, "summary": summary,
    }


# ═══════════════════════════════════════════════════════════
#  能力清单（主控 AI 看到的工具与说明书）
# ═══════════════════════════════════════════════════════════
def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


CAPABILITIES: list[dict[str, Any]] = [
    {
        "name": "client_create", "domain": "客户底座AI", "title": "新建客户档案", "handler": _client_create,
        "desc": "为一个新客户建立档案并生成 AI 客户画像。只在顾问明确说了客户名后再调用。",
        "parameters": _schema({
            "name": {"type": "string", "description": "客户全称"},
            "industry": {"type": "string"}, "city": {"type": "string"}, "scale": {"type": "string"},
            "description": {"type": "string", "description": "客户简介/业务"},
            "contact_name": {"type": "string"}, "contact_phone": {"type": "string"}, "contact_email": {"type": "string"},
        }, ["name"]),
    },
    {
        "name": "client_list", "domain": "客户底座AI", "title": "查客户", "handler": _client_list,
        "desc": "查已有客户档案（可按关键词），用于确认客户是否已建档。",
        "parameters": _schema({"keyword": {"type": "string"}}, []),
    },
    {
        "name": "job_create_from_jd", "domain": "岗位底座AI", "title": "建岗位 + AI 拆解 JD", "handler": _job_create_from_jd,
        "desc": "给客户建岗位，并由岗位底座 AI 把 JD 拆成人才画像（硬性要求/软性要求/风险点/必问清单/结构化要求），保存画像并写向量。需要 client_id（先 client_create 或 client_list 拿到）和 jd_text（JD 原文或详细需求描述）。",
        "parameters": _schema({
            "client_id": {"type": "integer"},
            "client_name": {"type": "string", "description": "没有 client_id 时可传客户名"},
            "jd_text": {"type": "string", "description": "JD 原文或详细需求描述"},
            "title": {"type": "string"}, "department": {"type": "string"}, "city": {"type": "string"},
            "headcount": {"type": "integer"}, "salary_min": {"type": "number"},
            "salary_max": {"type": "number"}, "salary_months": {"type": "integer"},
        }, ["jd_text"]),
    },
    {
        "name": "job_list", "domain": "岗位底座AI", "title": "查岗位", "handler": _job_list,
        "desc": "查岗位列表（可按 client_id 过滤）。",
        "parameters": _schema({"client_id": {"type": "integer", "description": "可选，按客户过滤"}}, []),
    },
    {
        "name": "candidate_add_from_text", "domain": "人才底座AI", "title": "简历文本入库", "handler": _candidate_add_from_text,
        "desc": "把顾问粘贴过来的简历文本解析、自动打标签并写入人才库（向量入库）。resume_text 必须是顾问提供的原文，不要自己杜撰。",
        "parameters": _schema({
            "resume_text": {"type": "string"}, "name": {"type": "string"},
            "source_channel": {"type": "string"},
        }, ["resume_text"]),
    },
    {
        "name": "candidate_search", "domain": "匹配底座AI", "title": "人才库混合检索", "handler": _candidate_search,
        "desc": "在内部人才库做语义+关键词+标签混合检索，返回匹配候选人与分数。query 建议写清画像（技能/年限/行业/城市/薪资）。简历隔离（硬约束）：为某个客户的岗位搜人时必须传 job_id（最推荐，自动按岗位所属客户隔离）或 client_id；只返回该客户购买 + 公共渠道的人，绝不返回其他客户购买的简历。两者都不传时只查公共（自有）渠道。",
        "parameters": _schema({
            "query": {"type": "string"},
            "job_id": {"type": "integer", "description": "为哪个岗位搜人（自动按岗位所属客户做简历隔离；最推荐）"},
            "client_id": {"type": "integer", "description": "客户视角（与 job_id 二选一同等；两者都传必须一致）"},
            "limit": {"type": "integer"},
        }, ["query"]),
    },
    {
        "name": "application_create", "domain": "推荐流程底座AI", "title": "加入推荐短名单", "handler": _application_create,
        "desc": "把候选人加入某岗位的推荐短名单（创建推荐单，初始阶段=简历筛选），并自动做 AI 人岗匹配打分/写推荐理由。只有用户明确点名或确认了人 → 岗位之后才调用。最稳的传法：candidate_name（候选人姓名）+ job_title（岗位名）+ client_name（客户名）；如果传 candidate_id 则必须是你确实拿到的 ID，系统会核对名字与 ID 一致性，防止建错单。",
        "parameters": _schema({
            "candidate_name": {"type": "string", "description": "候选人姓名（推荐，系统解析成 ID）"},
            "candidate_id": {"type": "integer", "description": "可选；有准确 ID 时才传"},
            "job_title": {"type": "string", "description": "岗位名称（推荐，系统解析成 ID）"},
            "client_name": {"type": "string", "description": "客户名称（配合 job_title 唯一定位岗位）"},
            "job_id": {"type": "integer", "description": "可选；有准确 ID 时才传"},
            "match_reason": {"type": "string"}, "notes": {"type": "string"},
            "expected_salary": {"type": "number"},
        }, []),
    },
    {
        "name": "progress_query", "domain": "推荐流程底座AI", "title": "查推荐进度", "handler": _progress_query,
        "desc": "按候选人/岗位/客户名字或单号查推荐单当前阶段、停留天数、下一步可推进阶段与最近事件；不传 keyword 查所有单。",
        "parameters": _schema({"keyword": {"type": "string"}}, []),
    },
    {
        "name": "application_detail", "domain": "推荐流程底座AI", "title": "看单子详情", "handler": _application_detail,
        "desc": "看某张推荐单的详情（匹配理由、面试/Offer/质保情况、最近事件）。",
        "parameters": _schema({"application_id": {"type": "integer"}}, ["application_id"]),
    },
    {
        "name": "client_progress", "domain": "客户底座AI", "title": "客户进展总览", "handler": _client_progress,
        "desc": "以客户为单位看进展：在招岗位、累计推荐人数、推进中各阶段分布、面试场次、推荐名单。传 client_name（推荐）或 client_id；不传则汇总所有服务中客户（服务客户列表）。回答「XX 客户推荐了多少人/进展如何」时调用；返回会自动把右侧面板切成客户进展。",
        "parameters": _schema({
            "client_name": {"type": "string"}, "client_id": {"type": "integer"},
        }, []),
    },
    {
        "name": "interview_list", "domain": "面试底座AI", "title": "查约面名单与结果（读）", "handler": _interview_list,
        "desc": "查约了面的候选人及结果：面试轮次、面试官、时间、通过/未通过/待面、均分与顾虑。按 client_name（推荐）/client_id 过滤，可不传看全部客户；可传 keyword。顾问问「给 XX 客户推荐的候选人有多少约面了/面试结果如何」时调用；返回会自动把右侧面板切成约面名单。",
        "parameters": _schema({
            "client_name": {"type": "string"}, "client_id": {"type": "integer"},
            "keyword": {"type": "string"},
        }, []),
    },
    {
        "name": "offer_list", "domain": "Offer底座AI", "title": "查 Offer 名单与状态（读）", "handler": _offer_list,
        "desc": "查 Offer 名单与状态（草稿/已发送/已接受/已拒绝/撤回）与薪资。按 client_name（推荐）/client_id 过滤，可不传看全部客户；status 可选 accepted/sent/rejected/withdrawn/draft。顾问问「已经发 Offer 的有几个/Offer 到哪一步了」时调用；返回会自动把右侧面板切成 Offer 名单。",
        "parameters": _schema({
            "client_name": {"type": "string"}, "client_id": {"type": "integer"},
            "status": {"type": "string"}, "keyword": {"type": "string"},
        }, []),
    },
    {
        "name": "workbench_status", "domain": "工作台底座AI", "title": "今日全局状态", "handler": _workbench_status,
        "desc": "查今天全局状态：活跃单子/在招岗位/待办/最优先待办/需要关注的数量。",
        "parameters": _schema({}, []),
    },
]

CAP_BY_NAME: dict[str, dict[str, Any]] = {c["name"]: c for c in CAPABILITIES}

TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": c["name"],
            "description": f"【{c['domain']}】{c['desc']}",
            "parameters": c["parameters"],
        },
    }
    for c in CAPABILITIES
]


def manifest_text() -> str:
    """给主控 AI 看的底座能力清单（按底座分组）。"""
    lines: list[str] = []
    current = None
    for c in CAPABILITIES:
        if c["domain"] != current:
            current = c["domain"]
            lines.append(f"■ {current}")
        lines.append(f"  · {c['name']}（{c['title']}）：{c['desc']}")
    return "\n".join(lines)


async def execute_capability(db: AsyncSession, name: str, args: dict, *, user_id: int) -> dict[str, Any]:
    """执行一个底座能力：校验存在 → 在 SAVEPOINT 内运行（失败不影响其它底座已产生的结果）。"""
    cap = CAP_BY_NAME.get(name)
    if not cap:
        return _err(f"系统没有名为 {name} 的能力。", code="UNKNOWN_CAPABILITY")
    if not isinstance(args, dict):
        args = {}
    from backend.infra.exceptions import OrionError
    try:
        async with db.begin_nested():
            res = await cap["handler"](db, user_id, args)
    except OrionError as e:
        res = _err(e.message, code=e.code)
    except Exception as e:  # noqa: BLE001
        logger.exception("capability %s failed", name)
        res = _err(f"底座执行时出错：{type(e).__name__}: {str(e)[:200]}")
    if not isinstance(res, dict):
        res = {"ok": True, "summary": str(res)}
    res.setdefault("ok", True)
    if not res.get("ok") and not res.get("error"):
        res["error"] = "执行失败"
    return res
