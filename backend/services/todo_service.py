"""待办引擎服务

六大分类 × 实时计算 × 动态重排 × 标记已办 × 主控AI早报风格总结。
不落待办表，从 applications 实时扫描。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta
from typing import Any

from sqlalchemy import func, select, or_, case
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Application, Job, Client, Candidate
from backend.schemas.common import write_memory_atom, ensure_utc
from backend.schemas.todo import (
    TodoItem, TodoGroup, WeeklyTodos,
    TodoCategory, CATEGORY_LABELS, CATEGORY_STAGES, CATEGORY_ORDER,
    TodoGenerateRequest, DismissTodoRequest,
    ReprioritizeRequest, ReprioritizeResult,
    TodoQuery, TodoStats,
)
from backend.schemas.application import STAGE_NAMES
from backend.infra.exceptions import NotFoundError

logger = logging.getLogger(__name__)

PRIORITY_LABELS: dict[int, str] = {0: "正常", 1: "紧急", 2: "客户催"}


async def generate_weekly_todos(
    db: AsyncSession, req: TodoGenerateRequest | None = None,
) -> WeeklyTodos:
    """扫描所有 active 的 application，按 stage 归入六分类"""
    now = datetime.now(timezone.utc)
    stmt = select(Application).where(Application.status == "active")
    rows = (await db.execute(stmt)).scalars().all()

    groups: dict[str, TodoGroup] = {cat: TodoGroup(category=cat, label=CATEGORY_LABELS.get(cat, cat))
                                     for cat in CATEGORY_ORDER}

    for app in rows:
        stage = app.stage or "screening"
        cat = _classify(stage)
        if cat is None:
            continue
        label = CATEGORY_LABELS.get(cat, cat)
        stage_name = STAGE_NAMES.get(stage, stage)
        ref = ensure_utc(app.updated_at or app.created_at) or now
        days = max(0, (now - ref).days)

        urgency = _calc_urgency(app.priority or 0, days, stage)
        item = TodoItem(
            id=f"{app.id}_{cat}",
            category=cat, category_label=label,
            title=f"{stage_name}",
            description=f"候选人: {app.candidate_id} 岗位: {app.job_id}",
            application_id=app.id,
            candidate_id=app.candidate_id,
            job_id=app.job_id,
            stage=stage, stage_name=stage_name,
            priority=app.priority or 0,
            priority_label=PRIORITY_LABELS.get(app.priority or 0, "正常"),
            days_in_stage=days,
            urgency_score=urgency,
            created_at=app.created_at,
        )
        groups[cat].items.append(item)
        groups[cat].count += 1
        if urgency >= 60:
            groups[cat].urgency_count += 1

    all_items: list[TodoItem] = []
    for cat in CATEGORY_ORDER:
        items = sorted(groups[cat].items, key=lambda i: -i.urgency_score)
        groups[cat].items = items
        all_items.extend(items)

    all_items.sort(key=lambda i: -i.urgency_score)
    top_3 = all_items[:3]
    need_attention = [i for i in all_items if i.priority == 2 or i.urgency_score >= 80]

    week_start = now - timedelta(days=now.weekday())
    week_end = week_start + timedelta(days=7)
    total = len(all_items)

    return WeeklyTodos(
        generated_at=now,
        week_start=week_start, week_end=week_end,
        total=total, active=total,
        groups=list(groups.values()),
        top_3=top_3,
        need_attention=need_attention,
    )


async def reprioritize(
    db: AsyncSession, req: ReprioritizeRequest,
) -> ReprioritizeResult:
    todos = req.todos
    if not todos:
        weekly = await generate_weekly_todos(db)
        todos = []
        for g in weekly.groups:
            todos.extend(g.items)
    if not todos:
        return ReprioritizeResult(items=[], changed=0, scores={})

    changed = 0
    scores: dict[str, int] = {}
    for item in todos:
        new_score = min(100, int(
            item.priority * 15 * (req.factor_customer_push or 2.0)
            + item.days_in_stage * 2 * (req.factor_days_stuck or 1.0)
            + 10  # base
        ))
        if new_score != item.urgency_score:
            item.urgency_score = new_score
            changed += 1
        scores[item.id] = new_score

    todos.sort(key=lambda i: -i.urgency_score)
    return ReprioritizeResult(
        items=todos[:req.limit],
        changed=changed,
        new_top=todos[0] if todos else None,
        scores=scores,
    )


async def dismiss_todo(
    db: AsyncSession, req: DismissTodoRequest,
    *, user_id: int,
) -> bool:
    # todo_id 形如 "<application_id>_<category>"，category 本身含下划线（pending_screen）
    app_id_str, sep, _category = req.todo_id.partition("_")
    if not sep or not app_id_str.isdigit():
        raise NotFoundError("待办", req.todo_id)

    await write_memory_atom(db, entity_type="application",
                            entity_id=int(app_id_str),
                            atom_type="event",
                            content=f"已办: {req.reason or '手动标记'}",
                            source="human", source_actor_id=user_id)
    return True


async def get_todo_stats(db: AsyncSession, query: TodoQuery | None = None) -> TodoStats:
    weekly = await generate_weekly_todos(db)
    all_items: list[TodoItem] = []
    for g in weekly.groups:
        all_items.extend(g.items)
    by_cat: dict[str, int] = {}
    for g in weekly.groups:
        if g.count:
            by_cat[g.category] = g.count
    return TodoStats(
        total=len(all_items),
        active=len(all_items),
        by_category=by_cat,
        oldest_age_days=max((i.days_in_stage for i in all_items), default=0),
        generated_at=datetime.now(timezone.utc),
    )


# ─── helpers ─────────────────────────────────────────────
def _classify(stage: str) -> str | None:
    for cat in CATEGORY_ORDER:
        if stage in CATEGORY_STAGES.get(cat, []):
            return cat
    return None


def _calc_urgency(priority: int, days: int, stage: str) -> int:
    score = 0
    score += priority * 20  # 0, 20, 40
    score += min(days * 2, 30)  # 停留天数
    # 接近终态的待办更急
    if stage in ("offer_pending", "offer_sent", "offer_accepted"):
        score += 10
    if stage in ("warranty",):
        score += 5
    # 面试相关
    if stage in ("interview_scheduled", "interviewing"):
        if days > 7:
            score += 15
    return min(100, score)
