"""上下文组装：按场景从记忆系统检索，控制 Token 预算"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.services.memory_service import query_for_ai_task

logger = logging.getLogger(__name__)

TASK_CONTEXTS: dict[str, dict] = {
    "jd_parse": {
        "entity_types": ["job"],
        "top_n": 5,
        "description": "JD拆解：历史同类岗位画像作为参考",
    },
    "resume_parse": {
        "entity_types": ["candidate"],
        "top_n": 3,
        "description": "简历解析：此人历史标签",
    },
    "match_scoring": {
        "entity_types": ["job", "candidate"],
        "top_n": 10,
        "description": "匹配打分：岗位画像 + 候选人标签 + 历史匹配案例",
    },
    "salary_advice": {
        "entity_types": ["salary", "job"],
        "top_n": 10,
        "description": "谈薪建议：历史成交区间 + 同类岗位薪资",
    },
    "client_briefing": {
        "entity_types": ["client"],
        "top_n": 8,
        "description": "客户简报：客户画像 + 历史合作记录",
    },
    "risk_assessment": {
        "entity_types": ["candidate", "application"],
        "top_n": 8,
        "description": "风险评估：候选人稳定性信号 + 历史异常案例",
    },
    "review_report": {
        "entity_types": ["application", "client", "job"],
        "top_n": 15,
        "description": "复盘报告：全流程事件 + 客户/岗位画像",
    },
    "master_daily": {
        "entity_types": ["application", "client"],
        "top_n": 20,
        "description": "主控早报：所有活跃单子 + 近期事件",
    },
}


async def build_context(
    db: AsyncSession,
    task_type: str,
    entity_ids: dict[str, int | None] | None = None,
    token_budget: int = 25000,
) -> dict[str, Any]:
    """为指定 task_type 组装上下文，返回 {"system_prompt": str, "reference_data": list[dict]}"""
    cfg = TASK_CONTEXTS.get(task_type, {})
    if not cfg:
        logger.warning("context: unknown task_type=%s, using minimal context", task_type)
        return {"system_prompt": "", "reference_data": []}

    # 统一成 memory_service.query_for_ai_task 需要的 {entity_type: [ids]} 结构
    eid_map: dict[str, list[int]] = {}
    for k, v in (entity_ids or {}).items():
        if v is None:
            continue
        if isinstance(v, (list, tuple, set)):
            vals = [int(x) for x in v if x is not None]
        else:
            vals = [int(v)]
        if vals:
            eid_map[str(k)] = vals

    atoms = []
    try:
        atoms = await query_for_ai_task(db, task_type, eid_map, token_budget=token_budget)
    except Exception as e:
        logger.warning("context: memory query failed (%s), proceeding without reference", e)

    reference_data = []
    total_tokens = 0
    for atom in atoms:
        item = {
            "id": atom.id,
            "entity_type": atom.entity_type,
            "entity_id": atom.entity_id,
            "atom_type": atom.atom_type,
            "tag_level": atom.tag_level,
            "content": atom.content,
        }
        content = item["content"] or ""
        est_tokens = len(content) // 2
        if total_tokens + est_tokens > token_budget:
            break
        reference_data.append(item)
        total_tokens += est_tokens

    logger.info("context: built for %s, %d references, ~%d tokens", task_type, len(reference_data), total_tokens)
    return {"system_prompt": "", "reference_data": reference_data}
