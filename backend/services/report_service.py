"""复盘报告服务（底座⑨）+ 工作台仪表盘 + 数据飞轮视图

职责：聚合全流程生成交付报告 + 内部复盘 + 飞轮写回 memory_atom。
"""
from __future__ import annotations

import html as html_lib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import (
    Application, ApplicationEvent, Candidate, CandidateTag, Client, Job,
    MemoryAtom, Offer, Warranty,
)
from backend.infra.exceptions import NotFoundError
from backend.schemas.application import STAGE_NAMES
from backend.schemas.common import PageResult, ensure_utc, write_memory_atom
from backend.schemas.report import (
    ReportGenerateRequest, Report, ReportSummary, ReportOut,
    ReportJobSection, ReportClientSection, ReportChannelSection,
    DashboardSnapshot, DataFlywheelView,
    ReportListQuery,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
# 复盘报告
# ─────────────────────────────────────────────────────────────
async def generate_report(
    db: AsyncSession, req: ReportGenerateRequest,
    *, user_id: int, actor_type: str = "human",
) -> ReportOut:
    now = datetime.now(timezone.utc)
    report_type = req.report_type

    job_sections: list[ReportJobSection] = []
    client_section: ReportClientSection | None = None

    if req.job_id:
        job = await db.get(Job, req.job_id)
        if not job or job.is_deleted:
            raise NotFoundError("岗位", req.job_id)
        job_sections.append(await _agg_job(db, job))
    elif req.client_id:
        client = await db.get(Client, req.client_id)
        if not client or client.is_deleted:
            raise NotFoundError("客户", req.client_id)
        jobs = (await db.execute(select(Job).where(Job.client_id == req.client_id, Job.is_deleted == False))).scalars().all()
        for j in jobs:
            job_sections.append(await _agg_job(db, j))
        client_section = await _agg_client(db, client, jobs)
    else:
        jobs = (await db.execute(select(Job).where(Job.is_deleted == False).limit(100))).scalars().all()
        for j in jobs:
            job_sections.append(await _agg_job(db, j))

    total_apps = sum(j.total_applications for j in job_sections)
    total_hired = sum(j.hired for j in job_sections)
    summary = ReportSummary(
        overview=f"共 {len(job_sections)} 个岗位，累计 {total_apps} 个推荐，录用 {total_hired} 人。",
        key_metrics={"jobs": len(job_sections), "applications": total_apps, "hired": total_hired},
    )
    generated_by = "rule"
    ai_recs: list[str] = []
    lessons: list[str] = []

    if req.use_ai:
        try:
            from backend.ai.tasks import report_narrative_ai
            payload = {
                "report_type": report_type,
                "jobs": [j.model_dump() for j in job_sections],
                "client": client_section.model_dump() if client_section else None,
                "total_applications": total_apps,
                "total_hired": total_hired,
            }
            ai = await report_narrative_ai(payload)
            if ai:
                generated_by = "ai"
                if ai.get("overview"):
                    summary.overview = ai["overview"]
                summary.highlights = ai.get("highlights") or []
                summary.concerns = ai.get("concerns") or []
                summary.action_items = ai.get("action_items") or []
                lessons = ai.get("lessons_learned") or []
                ai_recs = ai.get("ai_recommendations") or []
        except Exception as e:  # noqa: BLE001
            logger.warning("report: AI narrative failed (%s), keep rule summary", e)

    report = Report(
        report_type=report_type,
        title=f"{'交付' if report_type == 'delivery' else '内部复盘'}报告",
        generated_at=now,
        summary=summary,
        job_sections=job_sections,
        client_section=client_section,
        channel_section=ReportChannelSection(),
        lessons_learned=lessons,
        ai_recommendations=ai_recs,
        generated_by=generated_by,
    )

    markdown = _render_markdown(report) if req.format in ("markdown", "html") else None
    html = None
    if req.format == "html":
        html = "<html><body><pre style='white-space:pre-wrap;font-family:inherit'>" + html_lib.escape(markdown or "") + "</pre></body></html>"

    if req.persist or req.write_memory:
        await write_memory_atom(
            db, entity_type="system", entity_id=0, atom_type="report",
            content=f"生成{report_type}报告：{summary.overview}"[:2000],
            source=actor_type, source_actor_id=user_id,
            structured_data={"report_type": report_type, "job_id": req.job_id, "client_id": req.client_id,
                             "generated_by": generated_by, "title": report.title,
                             "format": req.format, "markdown": markdown,
                             "content": report.model_dump(mode="json")},
            related_client_id=req.client_id, related_job_id=req.job_id,
        )
        await write_audit(db, user_id, "generate", "report", None,
                          {"type": report_type, "generated_by": generated_by}, actor_type=actor_type)

    return ReportOut(
        report_type=report_type, title=report.title,
        format=req.format, content=report, markdown=markdown, html=html,
        generated_at=now, generated_by=generated_by,
    )


def _render_markdown(report: Report) -> str:
    lines = [f"# {report.title}", "", f"> 生成时间：{report.generated_at}", "", "## 总览", "", report.summary.overview, ""]
    if report.summary.key_metrics:
        lines.append("**关键指标**：" + "，".join(f"{k}={v}" for k, v in report.summary.key_metrics.items()))
        lines.append("")

    def _bullets(title: str, items: list[str]) -> None:
        if items:
            lines.append(f"### {title}")
            lines.extend(f"- {x}" for x in items)
            lines.append("")

    _bullets("亮点", report.summary.highlights)
    _bullets("风险与关注", report.summary.concerns)
    _bullets("行动项", report.summary.action_items)
    _bullets("经验教训", report.lessons_learned)
    _bullets("AI 建议", report.ai_recommendations)

    for js in report.job_sections:
        lines.append(f"## 岗位：{js.title}")
        lines.append(f"- 客户：{js.client_name or js.client_id}")
        lines.append(f"- 状态：{js.status}，HC {js.headcount}，已录用 {js.hired}")
        lines.append(f"- 推荐总数：{js.total_applications}，转化率：{js.conversion_rate}%")
        if js.funnel:
            lines.append("- 阶段分布：" + "，".join(f"{STAGE_NAMES.get(k, k)}={v}" for k, v in js.funnel.items()))
        lines.append("")
    if report.client_section:
        c = report.client_section
        lines.append(f"## 客户：{c.name}")
        lines.append(f"- 行业：{c.industry or '-'}，岗位 {c.total_jobs} 个，在招 {c.active_jobs} 个")
        lines.append("")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# 工作台仪表盘
# ─────────────────────────────────────────────────────────────
async def get_dashboard(db: AsyncSession, user_id: int | None = None) -> DashboardSnapshot:
    app_cnt = (await db.execute(select(func.count(Application.id)))).scalar() or 0
    active_apps = (await db.execute(
        select(func.count(Application.id)).where(
            Application.status == "active",
            Application.stage.notin_(["completed", "failed", "withdrawn"]),
        )
    )).scalar() or 0
    job_cnt = (await db.execute(
        select(func.count(Job.id)).where(Job.is_deleted == False, Job.status == "open")
    )).scalar() or 0
    client_cnt = (await db.execute(
        select(func.count(Client.id)).where(Client.is_deleted == False, Client.status == "active")
    )).scalar() or 0

    # 全流程漏斗
    rows = (await db.execute(
        select(Application.stage, func.count(Application.id)).group_by(Application.stage)
    )).all()
    funnel = {r[0] or "screening": int(r[1]) for r in rows}

    # 需要关注：客户催 / 阻塞 / 冻结
    need_attention = (await db.execute(
        select(func.count(Application.id)).where(
            (Application.priority >= 2) | (Application.status.in_(["blocked", "frozen"]))
        )
    )).scalar() or 0

    # 质保风险 / 逾期回访
    warranty_risks = (await db.execute(
        select(func.count(Warranty.id)).where(Warranty.risk_level.in_(["high", "critical"]))
    )).scalar() or 0
    overdue_actions = 0
    try:
        warranties = (await db.execute(select(Warranty))).scalars().all()
        now_date = datetime.now(timezone.utc).date()
        for w in warranties:
            for cp in (w.checkpoints or []):
                try:
                    sd = datetime.fromisoformat(cp.get("scheduled_date")).date() if cp.get("scheduled_date") else None
                    if sd and sd < now_date and cp.get("status") in ("pending", "skipped"):
                        overdue_actions += 1
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass

    # 待办
    todos: list[dict[str, Any]] = []
    try:
        from backend.services.todo_service import generate_weekly_todos
        weekly = await generate_weekly_todos(db)
        todos = [t.model_dump() for t in weekly.top_3]
    except Exception as e:  # noqa: BLE001
        logger.warning("dashboard: todos failed: %s", e)

    # 记忆统计
    memory_stats: dict[str, Any] = {}
    try:
        mem_rows = (await db.execute(
            select(MemoryAtom.tag_level, func.count(MemoryAtom.id)).group_by(MemoryAtom.tag_level)
        )).all()
        by_level = {r[0] or "event": int(r[1]) for r in mem_rows}
        total = int((await db.execute(select(func.count(MemoryAtom.id)))).scalar() or 0)
        memory_stats = {"total": total, "by_tag_level": by_level}
    except Exception:  # noqa: BLE001
        pass

    # 渠道
    channel_stats: list[dict[str, Any]] = []
    try:
        from backend.services.memory_service import aggregate_channel_effectiveness
        channel_stats = await aggregate_channel_effectiveness(db)
    except Exception:  # noqa: BLE001
        pass

    # 本月入职
    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    hired_rows = (await db.execute(
        select(Application.updated_at).where(
            Application.stage.in_(["warranty", "completed"]),
            Application.updated_at >= month_start.replace(tzinfo=None),
        )
    )).all()
    this_month_hired = len(hired_rows)

    # 主控 AI 早报（DeepSeek 生成，失败回落规则）
    master_brief = None
    brief_at = None
    if user_id is not None:
        try:
            from backend.ai.master import build_master_brief
            brief = await build_master_brief(db, user_id, use_ai=True, write_memory=False)
            master_brief = brief.get("daily_brief")
            brief_at = brief.get("generated_at")
        except Exception as e:  # noqa: BLE001
            logger.warning("dashboard: master brief failed: %s", e)

    return DashboardSnapshot(
        active_applications=active_apps,
        active_jobs=job_cnt,
        active_clients=client_cnt,
        today_actions=0,
        need_attention=need_attention,
        funnel_overall=funnel,
        this_month_hired=this_month_hired,
        warranty_risks=warranty_risks,
        overdue_actions=overdue_actions,
        todos=todos,
        memory_stats=memory_stats,
        channel_stats=channel_stats,
        master_brief=master_brief,
        master_brief_generated_at=brief_at,
    )


# ─────────────────────────────────────────────────────────────
# 数据飞轮五大视图
# ─────────────────────────────────────────────────────────────
async def get_flywheel(db: AsyncSession) -> DataFlywheelView:
    from backend.services.memory_service import (
        aggregate_client_profile, aggregate_job_profile,
        aggregate_channel_effectiveness, aggregate_salary_ranges,
    )

    client_profiles: list[dict[str, Any]] = []
    for cl in (await db.execute(select(Client).where(Client.is_deleted == False).limit(20))).scalars().all():
        view = await aggregate_client_profile(db, cl.id)
        view["name"] = cl.name
        view["industry"] = cl.industry
        client_profiles.append(view)

    job_profiles: list[dict[str, Any]] = []
    for j in (await db.execute(select(Job).where(Job.is_deleted == False).limit(20))).scalars().all():
        view = await aggregate_job_profile(db, j.id)
        view["title"] = j.title
        job_profiles.append(view)

    # 候选人标签：聚合 CandidateTag 表（真实标签数据） + 记忆原子总数
    tag_rows = (await db.execute(
        select(CandidateTag.tag_key, CandidateTag.tag_value, func.count(CandidateTag.id).label("cnt"))
        .group_by(CandidateTag.tag_key, CandidateTag.tag_value)
        .order_by(func.count(CandidateTag.id).desc())
        .limit(30)
    )).all()
    candidate_tags = [
        {"tag_key": r[0], "tag_value": r[1], "count": int(r[2])} for r in tag_rows
    ]

    channel_effectiveness = await aggregate_channel_effectiveness(db)
    salary_bands = await aggregate_salary_ranges(db)

    return DataFlywheelView(
        client_profiles=client_profiles,
        job_profiles=job_profiles,
        candidate_tags=candidate_tags,
        channel_effectiveness=channel_effectiveness,
        salary_bands=salary_bands,
        generated_at=datetime.now(timezone.utc),
    )


async def list_reports(
    db: AsyncSession, query: ReportListQuery,
    *, user_id: int,
) -> PageResult[ReportOut]:
    # 报告不落独立表：从记忆原子中取最近生成的报告记录
    stmt = (
        select(MemoryAtom)
        .where(MemoryAtom.atom_type == "report", MemoryAtom.source_actor_id == user_id)
        .order_by(MemoryAtom.created_at.desc())
        .limit(50)
    )
    atoms = (await db.execute(stmt)).scalars().all()
    items: list[ReportOut] = []
    for a in atoms:
        data = a.structured_data or {}
        if query.report_type and data.get("report_type") != query.report_type:
            continue
        raw_content = data.get("content")
        if isinstance(raw_content, dict):
            try:
                content = Report(**raw_content)
            except Exception:  # noqa: BLE001
                content = Report(report_type=data.get("report_type", "delivery"),
                                 title=data.get("title") or a.content or "报告", generated_at=a.created_at)
        else:
            content = Report(report_type=data.get("report_type", "delivery"),
                             title=data.get("title") or a.content or "报告", generated_at=a.created_at)
        items.append(ReportOut(
            id=str(a.id), report_type=data.get("report_type", "delivery"),
            title=content.title or data.get("title") or "报告", format=data.get("format", "json"),
            content=content, markdown=data.get("markdown"),
            generated_at=content.generated_at or a.created_at,
            generated_by=data.get("generated_by", content.generated_by or "rule"),
        ))
    page = query.page
    page_size = query.page_size
    start = (page - 1) * page_size
    return PageResult.build(items[start:start + page_size], len(items), page, page_size)


# ─── helpers ─────────────────────────────────────────────
async def _agg_job(db: AsyncSession, job: Job) -> ReportJobSection:
    apps = (await db.execute(
        select(Application).where(Application.job_id == job.id)
    )).scalars().all()
    funnel: dict[str, int] = {}
    for a in apps:
        s = a.stage or "screening"
        funnel[s] = funnel.get(s, 0) + 1
    hired = funnel.get("completed", 0) + funnel.get("onboarding", 0) + funnel.get("warranty", 0)
    client = await db.get(Client, job.client_id) if job.client_id else None

    # 渠道来源 top（按候选人 source_channel）
    src_cnt: dict[str, int] = {}
    for a in apps:
        cand = await db.get(Candidate, a.candidate_id)
        if cand and cand.source_channel:
            src_cnt[cand.source_channel] = src_cnt.get(cand.source_channel, 0) + 1
    top_sources = [{"channel": k, "count": v} for k, v in sorted(src_cnt.items(), key=lambda x: -x[1])[:5]]

    # 平均录用天数（入职及以后）
    days_list = []
    now = datetime.now(timezone.utc)
    for a in apps:
        if (a.stage or "") in ("warranty", "completed") and a.created_at:
            days_list.append((now - ensure_utc(a.updated_at or a.created_at)).days)
    avg_days = round(sum(days_list) / len(days_list), 1) if days_list else None

    return ReportJobSection(
        job_id=job.id, title=job.title, client_id=job.client_id,
        client_name=client.name if client else "",
        status=job.status or "open",
        salary_range=f"{job.salary_min or 0}-{job.salary_max or 0}",
        headcount=job.headcount or 1,
        hired=hired,
        total_applications=len(apps),
        funnel=funnel,
        avg_time_to_hire=avg_days,
        conversion_rate=round(hired / len(apps) * 100, 1) if apps else None,
        top_sources=top_sources,
    )


async def _agg_client(db: AsyncSession, cl: Client, jobs: list[Job]) -> ReportClientSection:
    funnel_agg: dict[str, int] = {}
    total_apps = 0
    total_hired = 0
    for j in jobs:
        apps = (await db.execute(select(Application).where(Application.job_id == j.id))).scalars().all()
        total_apps += len(apps)
        for a in apps:
            s = a.stage or "screening"
            funnel_agg[s] = funnel_agg.get(s, 0) + 1
            if s in ("warranty", "completed"):
                total_hired += 1
    return ReportClientSection(
        client_id=cl.id, name=cl.name, industry=cl.industry,
        total_jobs=len(jobs), total_hired=total_hired,
        active_jobs=sum(1 for j in jobs if j.status == "open"),
        total_revenue=None, avg_time_to_hire=None,
        conversion_rate=round(total_hired / total_apps * 100, 1) if total_apps else None,
        funnel_aggregate=funnel_agg,
    )
