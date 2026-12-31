"""执行AI：每单每步骤一个，任务结束销毁，无状态

只做两件事：把非结构化输入转成结构化结果，把结果总结成人话。
AI 不直接写业务数据库、不替人做业务决策（need_human_decision 只做提示）。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.ai import prompts
from backend.ai.llm import chat_json
from backend.services.memory_service import write_atom

logger = logging.getLogger(__name__)

ACTION_HANDLERS: dict[str, str] = {
    "parse_jd": "jd_parse",
    "parse_resume": "resume_parse",
    "match_score": "match_scoring",
    "salary_advice": "salary_advice",
    "client_briefing": "client_briefing",
    "risk_assessment": "risk_assessment",
    "review_report": "review_report",
    "auto_tag": "resume_parse",
    "match_reason": "match_scoring",
    "feedback_analysis": "risk_assessment",
    "daily_brief": "master_daily",
}

STAGE_NEXT_MAP: dict[str, str] = {
    "screening": "intent_confirmed",
    "intent_confirmed": "recommended",
    "recommended": "interview_scheduled",
    "interview_scheduled": "interviewing",
    "interviewing": "interview_passed",
    "interview_passed": "offer_pending",
    "offer_pending": "offer_sent",
    "offer_sent": "offer_accepted",
    "offer_accepted": "onboarding",
    "onboarding": "warranty",
    "warranty": "completed",
}

_PROMPT_BY_TASK: dict[str, str] = {
    "jd_parse": prompts.JD_PARSE_SYSTEM,
    "resume_parse": prompts.RESUME_PARSE_SYSTEM,
    "match_scoring": prompts.MATCH_SCORING_SYSTEM,
    "salary_advice": prompts.SALARY_ADVICE_SYSTEM,
    "client_briefing": prompts.CLIENT_BRIEFING_SYSTEM,
    "risk_assessment": prompts.RISK_ASSESSMENT_SYSTEM,
    "review_report": prompts.REVIEW_REPORT_SYSTEM,
    "master_daily": prompts.MASTER_DAILY_SYSTEM,
}

_EXECUTOR_SYSTEM = """你是招聘执行AI，只负责当前这一步任务，不替人做业务决策。
请根据任务类型与上下文返回 JSON：
{"summary": "一句话结论", "details": {}, "suggestions": ["..."], "risk_flags": ["..."], "need_human_decision": false}
只依据给定信息，不要编造。"""


def _summarize_ai_result(data: dict[str, Any]) -> str:
    for key in ("summary", "daily_brief", "overview", "match_reason", "analysis", "recommendation"):
        v = data.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()[:2000]
    if isinstance(data.get("delivery_report"), dict):
        outcome = data["delivery_report"].get("outcome")
        if outcome:
            return f"复盘完成：{outcome}"[:2000]
    if isinstance(data.get("items"), list):
        return f"产出 {len(data['items'])} 条结果"
    return "已完成本步骤分析"


async def execute_task(
    db: AsyncSession,
    application_id: int,
    current_stage: str,
    next_action: str,
    context: dict[str, Any],
    actor_id: int | None = None,
) -> dict[str, Any]:
    """执行单步AI任务，返回 {status, result, next_stage, need_human_decision}"""
    task_type = ACTION_HANDLERS.get(next_action, next_action)
    reference_data = context.get("reference_data", []) or []

    system = _PROMPT_BY_TASK.get(task_type, _EXECUTOR_SYSTEM)
    user = (
        f"任务：{next_action}（{task_type}）\n"
        f"当前阶段：{current_stage}\n"
        f"历史参考记忆：\n{json.dumps(reference_data[:12], ensure_ascii=False)[:8000]}\n"
        "请输出 JSON 结果。"
    )

    ai_data: dict[str, Any] | None = None
    try:
        data = await chat_json([
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ])
        if isinstance(data, dict):
            ai_data = data
        elif isinstance(data, list):
            ai_data = {"items": data}
    except Exception as e:  # noqa: BLE001
        logger.warning("executor: LLM failed (%s), fallback", e)

    if ai_data is not None:
        result_text = _summarize_ai_result(ai_data)
        result_data: dict[str, Any] = {"action": next_action, "task_type": task_type,
                                       "summary": result_text, "ai": ai_data}
        need_human = _needs_human(current_stage, next_action) or bool(ai_data.get("need_human_decision"))
        status = "ok"
    else:
        result_text = "AI 暂不可用，已回落规则判断，等待下一步处理"
        result_data = {"action": next_action, "task_type": task_type, "summary": result_text}
        need_human = _needs_human(current_stage, next_action)
        status = "fallback"

    try:
        await write_atom(
            db,
            entity_type="application",
            entity_id=application_id,
            atom_type="action",
            content=result_text[:2000],
            structured_data={"action": next_action, "task_type": task_type, "status": status},
            tag_level="event",
            source="ai",
            source_actor_id=actor_id,
            related_application_id=application_id,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("executor: memory write failed: %s", e)

    next_stage = current_stage
    if next_action in ("advance", "auto_advance") and not need_human:
        next_stage = STAGE_NEXT_MAP.get(current_stage, current_stage)

    return {
        "status": status,
        "result": result_data,
        "next_stage": next_stage,
        "need_human_decision": need_human,
    }


def _needs_human(stage: str, action: str) -> bool:
    """判断是否需要人出面：四步(①⑤⑥⑨)+异常"""
    human_stages = {"screening", "recommended", "offer_pending", "completed"}
    if stage in human_stages:
        return True
    if action in ("review", "approve", "reject", "confirm"):
        return True
    return False
