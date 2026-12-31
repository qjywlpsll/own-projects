"""AI请求路由器：管理执行AI生命周期"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.ai.context import build_context
from backend.ai.executor import execute_task
from backend.services.memory_service import write_atom

logger = logging.getLogger(__name__)


async def route_ai_request(
    db: AsyncSession,
    application_id: int,
    current_stage: str,
    next_action: str,
    entity_ids: dict[str, int | None] | None = None,
    actor_id: int | None = None,
    token_budget: int = 25000,
) -> dict[str, Any]:
    """路由AI请求：组装上下文 -> 执行 -> 返回结果

    Returns: {status, result, next_stage, need_human_decision, memory_id}
    """
    task_type = next_action
    ctx = await build_context(db, task_type, entity_ids, token_budget)

    result = await execute_task(
        db=db,
        application_id=application_id,
        current_stage=current_stage,
        next_action=next_action,
        context=ctx,
        actor_id=actor_id,
    )

    # 写执行记录到记忆
    try:
        await write_atom(
            db,
            entity_type="application",
            entity_id=application_id,
            atom_type="ai_execution",
            content="action={} stage={} -> {}".format(
                next_action, current_stage, result.get("next_stage", current_stage)
            )[:2000],
            structured_data=result,
            tag_level="event",
            source="ai",
            source_actor_id=actor_id,
            related_application_id=application_id,
        )
    except Exception as e:
        logger.warning("router: memory write failed: %s", e)

    return result