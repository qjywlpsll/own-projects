"""主控AI：全局视野，调度执行AI，向顾问汇报"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Application, ApplicationEvent, Client, Job
from backend.db.models import Candidate
from backend.schemas.application import STAGE_NAMES
from backend.schemas.common import ensure_utc, write_memory_atom
from backend.services.memory_service import write_atom

logger = logging.getLogger(__name__)

_TERMINAL = ("completed", "failed", "withdrawn")
_URGENT_NAMES = {0: "正常", 1: "紧急", 2: "客户催"}


async def _collect_active_apps(db: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    stmt = (
        select(Application)
        .where(
            Application.owner_id == user_id,
            Application.status == "active",
            Application.stage.notin_(list(_TERMINAL)),
        )
        .order_by(Application.priority.desc(), Application.updated_at.desc())
    )
    apps = (await db.execute(stmt)).scalars().all()
    now = datetime.now(timezone.utc)
    out: list[dict[str, Any]] = []
    for a in apps:
        cand = await db.get(Candidate, a.candidate_id)
        job = await db.get(Job, a.job_id)
        client = await db.get(Client, job.client_id) if job else None
        ref = ensure_utc(a.updated_at or a.created_at) or now
        out.append({
            "application_id": a.id,
            "candidate_name": cand.name if cand else f"候选人#{a.candidate_id}",
            "job_title": job.title if job else f"岗位#{a.job_id}",
            "client_name": client.name if client else "",
            "stage": a.stage,
            "stage_name": STAGE_NAMES.get(a.stage or "", a.stage or ""),
            "priority": a.priority or 0,
            "priority_label": _URGENT_NAMES.get(a.priority or 0, "正常"),
            "days_in_stage": max(0, (now - ref).days),
            "match_score": a.match_score,
            "expected_salary": a.expected_salary,
            "notes": a.notes,
        })
    return out


async def _collect_recent_events(db: AsyncSession, apps: list[dict[str, Any]], limit: int = 12) -> list[dict[str, Any]]:
    ids = [a["application_id"] for a in apps]
    if not ids:
        return []
    stmt = (
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id.in_(ids))
        .order_by(ApplicationEvent.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "application_id": e.application_id,
            "event_type": e.event_type,
            "content": e.content,
            "from_stage": e.from_stage,
            "to_stage": e.to_stage,
            "at": (ensure_utc(e.created_at).isoformat() if e.created_at else None),
        }
        for e in rows
    ]


def _rule_brief(apps: list[dict[str, Any]]) -> dict[str, Any]:
    lines = [f"你有 {len(apps)} 个活跃单子。"]
    alerts: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    urgent = [a for a in apps if a["priority"] >= 2]
    if urgent:
        lines.append("")
        for a in urgent[:3]:
            lines.append(f"!! #{a['application_id']} {a['candidate_name']} → {a['job_title']}：客户催过，建议优先看。")
            alerts.append({"application_id": a["application_id"], "stage": a["stage"], "reason": "客户催办"})
    offer_like = [a for a in apps if a["stage"] in ("offer_pending", "offer_sent", "offer_accepted")]
    if offer_like:
        lines.append("")
        for a in offer_like[:3]:
            lines.append(f"#{a['application_id']} {a['candidate_name']} 卡在「{a['stage_name']}」{a['days_in_stage']} 天了。")
    stuck = [a for a in apps if a["days_in_stage"] >= 3][:3]
    if stuck:
        lines.append("")
        lines.append("停留较久的：" + "；".join(
            f"#{a['application_id']} {a['candidate_name']}（{a['stage_name']} {a['days_in_stage']} 天）" for a in stuck
        ))
    ordered = [a["application_id"] for a in sorted(apps, key=lambda x: (-x["priority"], -x["days_in_stage"]))]
    for a in apps[:3]:
        suggestions.append({"application_id": a["application_id"], "action": f"先看 #{a['application_id']}：{a['stage_name']}"})
    lines.append("")
    lines.append("— AI 自动生成，最终决策由你做出。")
    return {
        "daily_brief": "\n".join(lines),
        "priority_order": ordered,
        "alerts": alerts,
        "suggestions": suggestions,
        "generated_by": "rule",
    }


async def build_master_brief(
    db: AsyncSession,
    user_id: int,
    *,
    use_ai: bool = True,
    write_memory: bool = False,
) -> dict[str, Any]:
    """生成主控AI早报：优先 DeepSeek，失败回落规则模板。"""
    apps = await _collect_active_apps(db, user_id)
    if not apps:
        result = {
            "daily_brief": "今天没有活跃单子。可以推进客户开拓，或者复盘一下已完成的单子。",
            "priority_order": [], "alerts": [], "suggestions": [], "generated_by": "rule",
        }
    else:
        ai_result = None
        if use_ai:
            try:
                from backend.ai.tasks import master_daily_ai
                events = await _collect_recent_events(db, apps)
                ai_result = await master_daily_ai(apps, events)
            except Exception as e:  # noqa: BLE001
                logger.warning("master: AI brief failed (%s), fallback to rule", e)
        if ai_result:
            result = dict(ai_result)
            result["generated_by"] = "ai"
        else:
            result = _rule_brief(apps)
    result["generated_at"] = datetime.now(timezone.utc)
    result["active_count"] = len(apps)
    result["applications"] = apps

    if write_memory:
        try:
            await write_atom(
                db,
                entity_type="system",
                entity_id=user_id,
                atom_type="daily_brief",
                content=result["daily_brief"][:2000],
                tag_level="event",
                source="ai",
                source_actor_id=user_id,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("master: daily brief memory write failed: %s", e)
    return result


async def generate_daily_brief(db: AsyncSession, user_id: int, *, use_ai: bool = True) -> str:
    """兼容旧调用：生成早报并写入记忆，返回早报文本。"""
    result = await build_master_brief(db, user_id, use_ai=use_ai, write_memory=True)
    return result["daily_brief"]


async def should_notify_human(db: AsyncSession, application_id: int) -> tuple[bool, str]:
    """判断是否需要通知顾问"""
    stmt = select(Application).where(Application.id == application_id)
    result = await db.execute(stmt)
    app = result.scalar_one_or_none()
    if not app:
        return False, ""
    human_stages = {"screening", "recommended", "offer_pending", "completed"}
    if app.stage in human_stages:
        return True, "当前阶段需要你决策: {}".format(app.stage)
    if app.priority >= 2:
        return True, "客户催办"
    return False, ""


async def prioritize(db: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    """重排优先级，返回排序后的活跃单子列表"""
    stmt = select(Application).where(
        Application.owner_id == user_id,
        Application.status == "active",
        Application.stage.notin_(list(_TERMINAL)),
    ).order_by(Application.priority.desc(), Application.updated_at.desc())
    result = await db.execute(stmt)
    apps = result.scalars().all()
    return [
        {
            "id": a.id,
            "candidate_id": a.candidate_id,
            "job_id": a.job_id,
            "stage": a.stage,
            "priority": a.priority,
            "match_score": a.match_score,
        }
        for a in apps
    ]
