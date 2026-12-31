"""岗位管理服务（底座②）

职责：CRUD + JD 拆解（JD→AI 拆解→profile→写 job_requirement）
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Application, Client, Job, JobRequirement
from backend.infra.exceptions import NotFoundError, StateError
from backend.schemas.common import PageResult, scope_clause, resolve_sort, write_memory_atom
from backend.schemas.job import (
    JobCreate, JobUpdate, JobOut, JobDetail, JobListQuery, JobRequirementCreate, JobRequirementOut,
    JobStatusUpdate, JDParseRequest, JDParseResult, JDSaveRequest,
    RequirementDraft, QuickCard,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)

_STAGE_NAMES = {
    "screening": "简历筛选", "intent_confirmed": "意向确认", "recommended": "已推荐",
    "interview_scheduled": "面试已排期", "interviewing": "面试中", "interview_passed": "面试通过",
}


async def create_job(
    db: AsyncSession,
    payload: JobCreate,
    *,
    user_id: int,
    actor_type: str = "human",
    ip: str | None = None,
) -> JobOut:
    # 验证 client 存在
    cl = await db.get(Client, payload.client_id)
    if not cl:
        raise NotFoundError("客户", payload.client_id)

    job = Job(
        client_id=payload.client_id,
        title=payload.title,
        department=payload.department,
        city=payload.city,
        headcount=payload.headcount,
        status=payload.status,
        salary_min=payload.salary_min,
        salary_max=payload.salary_max,
        salary_months=payload.salary_months,
        jd_raw=payload.jd_raw,
        profile=payload.profile,
        owner_id=user_id,
    )
    db.add(job)
    await db.flush()
    for req in payload.requirements or []:
        jr = JobRequirement(job_id=job.id, category=req.category, content=req.content,
                            weight=req.weight, is_must=req.is_must)
        db.add(jr)

    await write_audit(db, user_id, "create", "job", job.id, {"title": job.title}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="job", entity_id=job.id,
                            atom_type="action", content=f"创建岗位「{job.title}」",
                            source=actor_type, source_actor_id=user_id, related_client_id=payload.client_id)
    await db.flush()
    return await _to_out(db, job)


async def update_job(
    db: AsyncSession, job_id: int, payload: JobUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> JobOut:
    job = await _get(db, job_id)
    for k in ("client_id", "title", "department", "city", "headcount", "status",
              "salary_min", "salary_max", "salary_months", "jd_raw", "profile", "owner_id"):
        v = getattr(payload, k, None)
        if v is not None:
            if k == "client_id":
                cl = await db.get(Client, v)
                if not cl:
                    raise NotFoundError("客户", v)
            setattr(job, k, v)
    await write_audit(db, user_id, "update", "job", job_id, {"title": job.title}, ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="job", entity_id=job_id,
                            atom_type="action", content=f"更新岗位「{job.title}」",
                            source=actor_type, source_actor_id=user_id, related_client_id=job.client_id)
    await db.flush()
    return await _to_out(db, job)


async def update_job_status(
    db: AsyncSession, job_id: int, payload: JobStatusUpdate,
    *, user_id: int, actor_type: str = "human",
) -> JobOut:
    job = await _get(db, job_id)
    old = job.status
    job.status = payload.status
    await write_memory_atom(db, entity_type="job", entity_id=job_id,
                            atom_type="action", content=f"岗位「{job.title}」状态 {old}→{payload.status}",
                            source=actor_type, source_actor_id=user_id, related_client_id=job.client_id)
    await db.flush()
    return await _to_out(db, job)


async def get_job(db: AsyncSession, job_id: int) -> JobOut:
    return await _to_out(db, await _get(db, job_id))


async def get_job_detail(db: AsyncSession, job_id: int) -> JobDetail:
    job = await _get(db, job_id)
    return await _to_detail(db, job)


async def list_jobs(
    db: AsyncSession, query: JobListQuery,
    *, user_id: int, is_superuser: bool = False, data_scope: str = "all",
) -> PageResult[JobOut]:
    sc = scope_clause(Job, user_id=user_id, is_superuser=is_superuser, data_scope=data_scope)
    stmt = select(Job).where(Job.is_deleted == False)
    if query.client_id:
        stmt = stmt.where(Job.client_id == query.client_id)
    if query.status:
        stmt = stmt.where(Job.status == query.status)
    if query.city:
        stmt = stmt.where(Job.city == query.city)
    if query.department:
        stmt = stmt.where(Job.department == query.department)
    if query.owner_id:
        stmt = stmt.where(Job.owner_id == query.owner_id)
    if query.only_mine and user_id:
        stmt = stmt.where(Job.owner_id == user_id)
    if query.keyword:
        kw = f"%{query.keyword}%"
        stmt = stmt.where(or_(Job.title.ilike(kw), Job.jd_raw.ilike(kw)))
    if sc is not None:
        stmt = stmt.where(sc)
    cnt_stmt = select(func.count(Job.id)).where(Job.is_deleted == False)
    cnt_stmt = _reapply(cnt_stmt, stmt, Job)
    order = resolve_sort(Job, query.sort_by, query.sort_order, default="updated_at")
    stmt = stmt.order_by(order).offset(query.offset).limit(query.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [await _to_out(db, j) for j in rows]
    return PageResult.build(outs, total, query.page, query.page_size)


async def delete_job(db: AsyncSession, job_id: int, *, user_id: int, ip: str | None = None) -> None:
    job = await _get(db, job_id)
    job.is_deleted = True
    job.deleted_at = datetime.now(timezone.utc)
    await write_audit(db, user_id, "delete", "job", job_id, {"title": job.title}, ip=ip)
    await write_memory_atom(db, entity_type="job", entity_id=job_id,
                            atom_type="action", content=f"删除岗位「{job.title}」",
                            source="human", source_actor_id=user_id, related_client_id=job.client_id)
    await db.flush()


async def parse_jd(db: AsyncSession, req: JDParseRequest) -> JDParseResult:
    """JD 拆解：规则抽取兜底 + DeepSeek 结构化拆解（use_ai=True 时优先 AI）。"""
    jd = req.jd_text or ""
    rule = _rule_parse_jd(jd, req.title)
    if not req.use_ai:
        return rule

    ai: dict | None = None
    try:
        from backend.ai.tasks import parse_jd_ai
        ai = await parse_jd_ai(jd, req.title)
    except Exception as e:  # noqa: BLE001
        logger.warning("parse_jd: AI failed (%s), fall back to rule", e)
    if not ai:
        rule.warnings.append("AI 拆解不可用，已回落到规则结果")
        return rule

    hard = ai.get("hard_requirements") or []
    soft = ai.get("soft_requirements") or []
    risks = ai.get("risk_points") or []
    title = req.title or ai.get("title") or rule.title
    summary = ai.get("summary") or rule.summary

    quick_cards = rule.quick_cards
    if ai.get("category"):
        quick_cards.append(QuickCard(label="岗位类别", content=ai["category"]))
    if ai.get("headcount_reason"):
        quick_cards.append(QuickCard(label="招人原因", content=ai["headcount_reason"]))
    if hard:
        quick_cards.append(QuickCard(label="核心要求", content="；".join(hard[:6])))

    requirements: list[RequirementDraft] = []
    for h in hard:
        requirements.append(RequirementDraft(category="hard", content=h[:2000], weight=1.5, is_must=True))
    for s in soft:
        requirements.append(RequirementDraft(category="soft", content=s[:2000], weight=1.0, is_must=False))
    for r in risks:
        requirements.append(RequirementDraft(category="risk", content=r[:2000], weight=1.0, is_must=False))

    return JDParseResult(
        title=title,
        department=ai.get("department") or rule.department,
        city=ai.get("city") or rule.city,
        headcount=ai.get("headcount") or rule.headcount,
        salary_min=ai.get("salary_min") or rule.salary_min,
        salary_max=ai.get("salary_max") or rule.salary_max,
        salary_months=ai.get("salary_months") or rule.salary_months,
        summary=summary,
        hard_requirements=hard,
        soft_requirements=soft,
        risk_points=risks,
        quick_cards=quick_cards,
        must_ask=ai.get("must_ask") or [],
        suggested_keywords=list(dict.fromkeys(hard[:5] + soft[:3] + rule.suggested_keywords))[:10],
        requirements=requirements,
        generated_by="ai",
    )


def _rule_parse_jd(jd: str, title_hint: str | None = None) -> JDParseResult:
    """规则版 JD 拆解（无 LLM 时的兜底）。"""
    title = title_hint or _extract_title(jd)
    dept = _extract_dept(jd)
    city = _extract_city(jd)
    headcount = _extract_headcount(jd)
    salary_min, salary_max, months = _extract_salary(jd)
    hard, soft, risks = _extract_requirements(jd)
    requirements: list[RequirementDraft] = []
    for h in hard:
        requirements.append(RequirementDraft(category="hard", content=h[:2000], weight=1.5, is_must=True))
    for s in soft:
        requirements.append(RequirementDraft(category="soft", content=s[:2000], weight=1.0, is_must=False))
    for r in risks:
        requirements.append(RequirementDraft(category="risk", content=r[:2000], weight=1.0, is_must=False))
    quick_cards = []
    if dept:
        quick_cards.append(QuickCard(label="部门", content=dept))
    if hard:
        quick_cards.append(QuickCard(label="核心要求", content="；".join(hard[:6])))
    return JDParseResult(
        title=title, department=dept, city=city,
        headcount=headcount, salary_min=salary_min, salary_max=salary_max, salary_months=months,
        summary=f"{title} · {dept or '通用'}" if title else "",
        hard_requirements=hard, soft_requirements=soft, risk_points=risks,
        quick_cards=quick_cards,
        must_ask=["确认岗位优先级与到岗时间", "确认薪资预算上限与弹性", "确认硬性要求是否一票否决"],
        suggested_keywords=(hard[:5] + soft[:3]),
        requirements=requirements,
        generated_by="rule",
    )


async def save_parse_result(db: AsyncSession, req: JDSaveRequest, *, user_id: int) -> JobDetail:
    job = await _get(db, req.job_id)
    parsed = req.parsed
    if parsed.title:
        job.title = parsed.title
    if parsed.department:
        job.department = parsed.department
    if parsed.city:
        job.city = parsed.city
    if parsed.headcount:
        job.headcount = parsed.headcount
    if parsed.salary_min:
        job.salary_min = parsed.salary_min
    if parsed.salary_max:
        job.salary_max = parsed.salary_max
    if parsed.salary_months:
        job.salary_months = parsed.salary_months
    job.profile = {
        "hard_requirements": parsed.hard_requirements,
        "soft_requirements": parsed.soft_requirements,
        "risk_points": parsed.risk_points,
        "summary": parsed.summary or "",
    }
    if req.overwrite_requirements:
        from sqlalchemy import delete
        await db.execute(delete(JobRequirement).where(JobRequirement.job_id == job.id))
        for rd in parsed.requirements:
            jr = JobRequirement(job_id=job.id, category=rd.category, content=rd.content,
                                weight=rd.weight, is_must=rd.is_must)
            db.add(jr)
    if req.index_vectors:
        try:
            await _index_job_vectors(job, parsed)
        except Exception as e:  # noqa: BLE001
            logger.warning("save_parse: job vector index failed: %s", e)
    await write_memory_atom(db, entity_type="job", entity_id=job.id,
                            atom_type="action", content=f"JD拆解结果已保存「{job.title}」",
                            source="ai" if parsed.generated_by == "ai" else "system",
                            related_client_id=job.client_id)
    await write_memory_atom(db, entity_type="job", entity_id=job.id,
                            atom_type="observation", tag_level="long_term",
                            content=f"岗位画像：{parsed.summary or job.title}"[:2000],
                            structured_data={"profile": job.profile, "must_ask": parsed.must_ask},
                            source="ai" if parsed.generated_by == "ai" else "system",
                            related_client_id=job.client_id)
    await db.flush()
    return await _to_detail(db, job)


# ─── helpers ─────────────────────────────────────────────
async def _get(db: AsyncSession, job_id: int) -> Job:
    stmt = select(Job).where(Job.id == job_id, Job.is_deleted == False)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if not row:
        raise NotFoundError("岗位", job_id)
    return row


async def _to_out(db: AsyncSession, job: Job) -> JobOut:
    req_count_stmt = select(func.count(JobRequirement.id)).where(JobRequirement.job_id == job.id)
    req_cnt = (await db.execute(req_count_stmt)).scalar() or 0
    client = await db.get(Client, job.client_id) if job.client_id else None
    owner_name = None
    if job.owner_id:
        from backend.db.models import User
        owner = await db.get(User, job.owner_id)
        if owner:
            owner_name = owner.display_name or owner.username
    app_cnt = (await db.execute(select(func.count(Application.id)).where(Application.job_id == job.id))).scalar() or 0
    hired_cnt = (await db.execute(
        select(func.count(Application.id)).where(
            Application.job_id == job.id,
            Application.stage.in_(["offer_accepted", "onboarding", "warranty", "completed"]),
        )
    )).scalar() or 0
    return JobOut(
        id=job.id, client_id=job.client_id, title=job.title,
        client_name=client.name if client else None,
        department=job.department, city=job.city, headcount=job.headcount or 1,
        status=job.status or "open",
        salary_min=job.salary_min, salary_max=job.salary_max, salary_months=job.salary_months,
        jd_raw=job.jd_raw, profile=job.profile, owner_id=job.owner_id,
        owner_name=owner_name,
        created_at=job.created_at, updated_at=job.updated_at,
        requirement_count=req_cnt,
        application_count=int(app_cnt),
        hired_count=int(hired_cnt),
    )


async def _index_job_vectors(job: Job, parsed: JDParseResult) -> int:
    """把 JD 切块写入 Milvus job_chunks。"""
    from backend.vectors.chunker import jd_chunker
    from backend.vectors.embed import embed_texts
    from backend.vectors.milvus_client import insert_batch, delete_by_expr

    text = (job.jd_raw or "").strip()
    if not text:
        text = "\n".join(filter(None, [
            parsed.summary,
            "岗位职责/任职要求：\n" + "\n".join(parsed.hard_requirements + parsed.soft_requirements),
        ]))
    chunks = jd_chunker(text)
    if not chunks and text:
        chunks = [{"text": text[:500], "section": "other", "chunk_index": 0}]
    if not chunks:
        return 0
    vectors = embed_texts([c["text"] for c in chunks])
    try:
        delete_by_expr("job_chunks", f"job_id == {job.id}")
    except Exception as e:  # noqa: BLE001
        logger.warning("job vector index: delete old chunks failed: %s", e)
    rows = []
    for i, (ch, vec) in enumerate(zip(chunks, vectors)):
        rows.append({
            "job_id": int(job.id),
            "client_id": int(job.client_id or 0),
            "chunk_index": int(ch.get("chunk_index", i)),
            "section": (ch.get("section") or "other")[:32],
            "text": ch["text"][:65535],
            "owner_id": int(job.owner_id or 0),
            "status": "active",
            "vector": vec,
        })
    return insert_batch("job_chunks", rows)


async def _to_detail(db: AsyncSession, job: Job) -> JobDetail:
    reqs = (await db.execute(select(JobRequirement).where(JobRequirement.job_id == job.id))).scalars().all()
    req_outs = [JobRequirementOut.model_validate(r) for r in reqs]
    base = await _to_out(db, job)
    vector_status = base.vector_status
    try:
        from backend.vectors.milvus_client import get_client
        mc = get_client()
        if mc.has_collection("job_chunks"):
            res = mc.query("job_chunks", filter=f"job_id == {job.id}", output_fields=["count(*)"])
            n = int(res[0]["count(*)"] or 0) if res else 0
            vector_status = "done" if n > 0 else "pending"
    except Exception:  # noqa: BLE001
        pass
    detail_data = base.model_dump()
    detail_data["vector_status"] = vector_status
    return JobDetail(**detail_data, requirements=req_outs)


def _extract_title(jd: str) -> str:
    import re
    m = re.search(r'((?:高级\s*|资深\s*|初级\s*|实习\s*)?(?:Java|Python|前端|后端|全栈|算法|测试|运维|产品|运营|销售|设计|HR|财务|数据|架构|Android|iOS|C\+\+).{0,30}(?:工程师|经理|专员|总监|主管|负责人))', jd, re.I)
    return m.group(1).strip() if m else "未识别岗位"


def _extract_dept(jd: str) -> str | None:
    import re
    m = re.search(r'(?:部门|团队|事业部|所属部门)[：:]\s*([^\n，,。]+)', jd)
    return m.group(1).strip() if m else None


def _extract_city(jd: str) -> str | None:
    import re
    m = re.search(r'(?:地点|城市|工作地址|工作地点|base)[：:\s]\s*([^\n，,。\s]+)', jd, re.I)
    return m.group(1).strip() if m else None


def _extract_headcount(jd: str) -> int | None:
    import re
    m = re.search(r'(?:招聘人数|招人数量|人数|招聘)[：:\s]*([1-9]\d?)\s*人', jd)
    if not m:
        m = re.search(r'([1-9]\d?)\s*人(?:急招|在招)?', jd)
    return int(m.group(1)) if m else None


def _extract_salary(jd: str) -> tuple[float | None, float | None, int | None]:
    import re
    lo = hi = None
    m = re.search(r'(\d+(?:\.\d+)?)\s*[kK千]?\s*[-~—至到]\s*(\d+(?:\.\d+)?)\s*[kK千]', jd)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        if max(lo, hi) < 1000:  # 以 k 为单位
            lo, hi = lo * 1000, hi * 1000
    months = None
    mm = re.search(r'(\d{1,2})\s*薪', jd)
    if mm:
        v = int(mm.group(1))
        if 12 <= v <= 24:
            months = v
    return lo, hi, months


def _extract_requirements(jd: str) -> tuple[list[str], list[str], list[str]]:
    hard: list[str] = []
    soft: list[str] = []
    risks: list[str] = []
    import re
    soft_kw = re.compile(r'沟通|团队|协作|抗压|学习|责任心|主动|逻辑|表达|驱动|推动')
    sec = None
    for raw in jd.splitlines():
        line = raw.strip()
        if not line:
            continue
        if len(line) <= 30 and re.search(r'岗位职责|工作职责|职位描述|职责描述|工作内容', line):
            sec = "duty"; continue
        if len(line) <= 30 and re.search(r'任职要求|任职资格|岗位要求|职位要求|应聘要求|任职条件|技能要求', line):
            sec = "req"; continue
        if len(line) <= 30 and re.search(r'加分项|优先条件|加分条件', line):
            sec = "bonus"; continue
        if len(line) <= 30 and re.search(r'薪资|福利|待遇|岗位名称|部门|地点', line):
            sec = "meta"; continue
        if len(line) <= 30 and re.search(r'岗位职责|任职要求', line):
            sec = None
        if sec in ("req", "bonus"):
            item = re.sub(r'^[\s\d]+[\.、）)\)]?\s*', '', line)
            item = re.sub(r'^[-·•*]\s*', '', item).strip()
            if not item or len(item) < 2:
                continue
            if sec == "bonus" or soft_kw.search(item):
                soft.append(item)
            else:
                hard.append(item)
    if not hard and not soft:
        hard_pats = [
            r'(?:熟悉|精通|熟练|掌握|了解)\s*\S{2,40}',
            r'\d+\s*年(?:以上)?[^，。；\n]{0,10}经验',
            r'(?:本科|硕士|博士|研究生|大专|统招)[^，。；\n]{0,10}',
        ]
        for p in hard_pats:
            for m in re.finditer(p, jd):
                hard.append(m.group(0).strip())
        for m in re.finditer(r'[^，。；\n]{0,12}(?:沟通|团队|抗压|学习|责任心|主动|逻辑|表达|协作)[^，。；\n]{0,12}', jd):
            soft.append(m.group(0).strip())
    hard = list(dict.fromkeys(hard))
    soft = list(dict.fromkeys(soft))
    if re.search(r'加班|出差|驻场|外包|派遣|996|大小周|异地', jd):
        risks.append("可能涉及加班/出差/驻场等")
    return hard, soft, risks


def _reapply(count_base: Any, filter_stmt: Any, model: Any) -> Any:
    from sqlalchemy import select as _select
    if not hasattr(filter_stmt, "whereclause"):
        return count_base
    for clause in filter_stmt.whereclause.operands if hasattr(filter_stmt.whereclause, "operands") else [filter_stmt.whereclause]:
        if clause is not None and not isinstance(clause, bool):
            count_base = count_base.where(clause)
    return count_base
