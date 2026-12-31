"""记忆系统底座⑩：原子写入 + 多视图聚合检索。
五个数据底座视图 = 按 entity 聚合的查询。
四级标签：long_term > event > insight > correction。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select, func, desc, and_, or_, true
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import MemoryAtom
from backend.schemas.common import ensure_utc
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)

# 标签优先级权重：correction(最高) > long_term > insight > event(最低且有保质期)
TAG_LEVEL_PRIORITY = {
    "correction": 4,
    "long_term": 3,
    "insight": 2,
    "event": 1,
}

# 默认保质期（event 级）
DEFAULT_EVENT_EXPIRY_DAYS = 90


def _tag_level_priority(level: str) -> int:
    return TAG_LEVEL_PRIORITY.get(level, 0)


async def write_atom(
    db: AsyncSession,
    *,
    entity_type: str,
    entity_id: int,
    atom_type: str,
    content: str,
    structured_data: Optional[dict] = None,
    tag_level: str = "event",
    source: str = "ai",
    source_actor_id: Optional[int] = None,
    related_application_id: Optional[int] = None,
    related_job_id: Optional[int] = None,
    related_client_id: Optional[int] = None,
    is_confirmed: bool = False,
    expires_at: Optional[datetime] = None,
    user_id: Optional[int] = None,
    ip: Optional[str] = None,
) -> MemoryAtom:
    """写入一条记忆原子。

    tag_level 自动判断规则：
    - atom_type=correction → tag_level=correction
    - atom_type=insight / is_confirmed=False → tag_level=insight
    - atom_type=observation / decision → tag_level=long_term
    - 默认 event

    若 expires_at 未指定且 tag_level=event，自动设为 now + 90天。
    """
    # 自动判断 tag_level
    auto_level = tag_level
    if atom_type == "correction":
        auto_level = "correction"
    elif atom_type == "insight":
        auto_level = "insight"
    elif atom_type in ("observation", "decision"):
        auto_level = auto_level if auto_level != "event" else "long_term"

    if expires_at is None and auto_level == "event":
        expires_at = datetime.now(timezone.utc) + timedelta(days=DEFAULT_EVENT_EXPIRY_DAYS)

    atom = MemoryAtom(
        entity_type=entity_type,
        entity_id=entity_id,
        atom_type=atom_type,
        content=content,
        structured_data=structured_data,
        tag_level=auto_level,
        source=source,
        source_actor_id=source_actor_id,
        related_application_id=related_application_id,
        related_job_id=related_job_id,
        related_client_id=related_client_id,
        is_confirmed=is_confirmed,
        expires_at=expires_at,
        embedding_status="pending",
    )
    db.add(atom)
    await db.flush()

    # 审计
    if user_id:
        await write_audit(
            db, user_id=user_id, action="create", resource_type="memory_atom",
            resource_id=atom.id,
            detail={"entity_type": entity_type, "entity_id": entity_id, "tag_level": auto_level},
            ip=ip, actor_type=source,
        )

    logger.info(
        "memory_service: wrote atom id=%d entity=%s/%d tag=%s source=%s",
        atom.id, entity_type, entity_id, auto_level, source,
    )
    return atom


async def query_by_entity(
    db: AsyncSession,
    entity_type: str,
    entity_id: int,
    *,
    limit: int = 50,
    offset: int = 0,
    tag_levels: Optional[list[str]] = None,
) -> tuple[list[MemoryAtom], int]:
    """按实体查询记忆原子列表（分页，支持 tag_level 过滤）。"""
    conditions = [
        MemoryAtom.entity_type == entity_type,
        MemoryAtom.entity_id == entity_id,
    ]
    if tag_levels:
        conditions.append(MemoryAtom.tag_level.in_(tag_levels))

    count_stmt = select(func.count(MemoryAtom.id)).where(and_(*conditions))
    count_result = await db.execute(count_stmt)
    total = count_result.scalar() or 0

    stmt = (
        select(MemoryAtom)
        .where(and_(*conditions))
        .order_by(desc(MemoryAtom.created_at))
    )
    result = await db.execute(stmt)
    atoms = list(result.scalars().all())

    # 按四级标签优先级排序（correction > long_term > insight > event），同级按时间倒序
    atoms.sort(key=lambda a: (-_tag_level_priority(a.tag_level), -(ensure_utc(a.created_at).timestamp() if a.created_at else 0)))
    return atoms[offset:offset+limit], total


async def query_by_context(
    db: AsyncSession,
    *,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    related_application_id: Optional[int] = None,
    related_job_id: Optional[int] = None,
    related_client_id: Optional[int] = None,
    tag_levels: Optional[list[str]] = None,
    keyword: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[MemoryAtom], int]:
    """多条件上下文检索（条件间 OR；keyword 为内容模糊匹配）。
    不传任何条件时返回最近的记忆原子（内部全量视角）。"""
    or_conds = []
    if entity_type and entity_id:
        or_conds.append(
            and_(MemoryAtom.entity_type == entity_type, MemoryAtom.entity_id == entity_id)
        )
    if related_application_id:
        or_conds.append(MemoryAtom.related_application_id == related_application_id)
    if related_job_id:
        or_conds.append(MemoryAtom.related_job_id == related_job_id)
    if related_client_id:
        or_conds.append(MemoryAtom.related_client_id == related_client_id)

    conditions: list[Any] = []
    if or_conds:
        conditions.append(or_(*or_conds))
    if keyword and keyword.strip():
        conditions.append(MemoryAtom.content.like(f"%{keyword.strip()}%"))
    if tag_levels:
        conditions.append(MemoryAtom.tag_level.in_(tag_levels))

    where_clause = and_(*conditions) if conditions else true()
    count_stmt = select(func.count(MemoryAtom.id)).where(where_clause)
    count_result = await db.execute(count_stmt)
    total = count_result.scalar() or 0

    stmt = (
        select(MemoryAtom)
        .where(where_clause)
        .order_by(desc(MemoryAtom.created_at))
        .offset(offset)
        .limit(limit)
    )
    result = await db.execute(stmt)
    atoms = list(result.scalars().all())
    return atoms, total


async def query_for_ai_task(
    db: AsyncSession,
    task_type: str,
    entity_ids: dict[str, list[int]],
    token_budget: int = 25000,
) -> list[MemoryAtom]:
    """为 AI 任务检索记忆 — 按场景组装 + Token 预算。

    task_type: 'client_briefing' / 'jd_parse' / 'match_scoring' /
               'salary_advice' / 'risk_assessment' / 'review_report'

    entity_ids: e.g. {"client": [1], "job": [3], "candidate": [5]}

    策略：先在相关维度按优先级检索，估算 token，超过预算则截断。
    估算：平均每条 ~200 tokens。
    """
    max_atoms = token_budget // 200  # 粗略估算
    if max_atoms < 1:
        max_atoms = 1
    if max_atoms > 100:
        max_atoms = 100

    all_atoms: list[MemoryAtom] = []

    # 按场景决定检索哪些维度
    task_entity_map = {
        "client_briefing": ["client"],
        "jd_parse": ["client", "job"],
        "match_scoring": ["job", "candidate"],
        "salary_advice": ["job"],
        "risk_assessment": ["client", "candidate"],
        "review_report": ["client", "job", "candidate"],
    }

    target_entities = task_entity_map.get(task_type, ["client", "job", "candidate"])

    for etype in target_entities:
        ids = entity_ids.get(etype, [])
        for eid in ids:
            atoms, _ = await query_by_entity(
                db, entity_type=etype, entity_id=eid,
                limit=min(max_atoms - len(all_atoms), 30),
                tag_levels=["correction", "long_term", "insight"],
            )
            all_atoms.extend(atoms)
            if len(all_atoms) >= max_atoms:
                break
        if len(all_atoms) >= max_atoms:
            break

    # 如果还不够，放宽到 event 级
    if len(all_atoms) < max_atoms // 2:
        for etype in target_entities:
            ids = entity_ids.get(etype, [])
            for eid in ids:
                atoms, _ = await query_by_entity(
                    db, entity_type=etype, entity_id=eid,
                    limit=min(max_atoms - len(all_atoms), 30),
                )
                all_atoms.extend(atoms)
                if len(all_atoms) >= max_atoms:
                    break
            if len(all_atoms) >= max_atoms:
                break

    # 去重 + 按优先级排序
    seen: set[int] = set()
    unique: list[MemoryAtom] = []
    for a in all_atoms:
        if a.id not in seen:
            seen.add(a.id)
            unique.append(a)
    unique.sort(key=lambda a: (-_tag_level_priority(a.tag_level), -(ensure_utc(a.created_at).timestamp() if a.created_at else 0)))

    return unique[:max_atoms]


# ── 五个数据底座视图（聚合） ──


async def aggregate_client_profile(db: AsyncSession, client_id: int) -> dict:
    """聚合客户画像视图：entity_type=client 的全部 memory_atom。"""
    atoms, total = await query_by_entity(db, entity_type="client", entity_id=client_id, limit=500)
    summary_parts = [a.content for a in atoms if a.atom_type in ("observation", "decision", "correction", "insight")]
    by_level: dict[str, int] = {}
    for a in atoms:
        by_level[a.tag_level or "event"] = by_level.get(a.tag_level or "event", 0) + 1
    return {
        "client_id": client_id,
        "total_atoms": total,
        "summary": "\n".join(summary_parts[:20]),
        "tags": [a.structured_data for a in atoms if a.structured_data],
        "recent_events": [
            {"type": a.atom_type, "content": a.content, "at": a.created_at.isoformat() if a.created_at else None}
            for a in atoms[:10]
        ],
        "by_tag_level": by_level,
    }


async def aggregate_job_profile(db: AsyncSession, job_id: int) -> dict:
    atoms, total = await query_by_entity(db, entity_type="job", entity_id=job_id, limit=500)
    by_level: dict[str, int] = {}
    for a in atoms:
        by_level[a.tag_level or "event"] = by_level.get(a.tag_level or "event", 0) + 1
    return {
        "job_id": job_id,
        "total_atoms": total,
        "insights": [a.content for a in atoms if a.tag_level in ("correction", "insight", "long_term")],
        "recent": [a.content for a in atoms[:10]],
        "by_tag_level": by_level,
    }


async def aggregate_candidate_tags(db: AsyncSession, candidate_id: int) -> dict:
    atoms, total = await query_by_entity(db, entity_type="candidate", entity_id=candidate_id, limit=500)
    confirmed_tags = [a.structured_data for a in atoms if a.is_confirmed and a.structured_data]
    unconfirmed = [a.structured_data for a in atoms if not a.is_confirmed and a.structured_data]
    return {
        "candidate_id": candidate_id,
        "total_atoms": total,
        "confirmed_tags": confirmed_tags,
        "unconfirmed_tags": unconfirmed,
        "recent_events": [a.content for a in atoms[:10]],
    }


async def aggregate_channel_effectiveness(db: AsyncSession) -> list[dict]:
    """渠道效果聚合视图：按 source_channel 统计。"""
    try:
        from backend.db.models import Candidate
        from sqlalchemy import func as sa_func
        stmt = (
            select(Candidate.source_channel, sa_func.count(Candidate.id))
            .where(Candidate.source_channel.isnot(None))
            .group_by(Candidate.source_channel)
            .order_by(desc(sa_func.count(Candidate.id)))
        )
        result = await db.execute(stmt)
    except Exception:
        # Candidate 模型可能没有 source_channel 字段在 SQLA 2.0 映射方式不同
        return []

    return [
        {"channel": row[0], "count": row[1]}
        for row in result.all()
    ]


async def aggregate_salary_ranges(db: AsyncSession) -> list[dict]:
    """薪资成交区间聚合视图。"""
    try:
        from backend.db.models import Application
        from sqlalchemy import func as sa_func
        stmt = (
            select(Application.offered_salary, sa_func.count(Application.id))
            .where(
                Application.offered_salary.isnot(None),
                Application.stage.in_(["offer_accepted", "onboarding", "warranty", "completed"]),
            )
            .group_by(Application.offered_salary)
            .order_by(desc(sa_func.count(Application.id)))
        )
        result = await db.execute(stmt)
    except Exception:
        return []

    rows = result.all()
    if not rows:
        return []

    salaries = sorted([row[0] for row in rows if row[0]])
    def _pct(p: float) -> float:
        if not salaries:
            return 0
        idx = int(round((len(salaries) - 1) * p))
        return salaries[idx]
    return [
        {
            "min": min(salaries) if salaries else 0,
            "max": max(salaries) if salaries else 0,
            "avg": sum(salaries) / len(salaries) if salaries else 0,
            "count": len(salaries),
            "p25": _pct(0.25), "p50": _pct(0.5), "p75": _pct(0.75),
        }
    ]
