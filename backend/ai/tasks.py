"""AI 任务实现层：把各业务场景的非结构化输入交给 LLM，产出结构化结果。

所有函数都是"失败可降级"：调用方在拿到 None / 抛异常时回落到规则结果，
保证业务主流程不被 LLM 故障拖垮（换掉 LLM 业务照跑）。
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from backend.ai import prompts
from backend.ai.llm import chat_json

logger = logging.getLogger(__name__)


def _str_list(value: Any, *, limit: int = 30) -> list[str]:
    """把 LLM 返回的 list/str 规整成非空字符串列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        value = [v.strip() for v in re.split(r"[\n；;]+", value) if v.strip()]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("content") or item.get("value") or item.get("name") or item.get("question") or ""
        text = str(item).strip()
        if text and text not in out:
            out.append(text[:500])
        if len(out) >= limit:
            break
    return out


def _to_int(v: Any) -> int | None:
    try:
        if v is None or v == "":
            return None
        return int(float(v))
    except Exception:  # noqa: BLE001
        return None


def _to_float(v: Any) -> float | None:
    try:
        if v is None or v == "":
            return None
        return float(v)
    except Exception:  # noqa: BLE001
        return None


async def _json_chat(system_prompt: str, user_prompt: str) -> dict | None:
    try:
        data = await chat_json([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ])
        if isinstance(data, list):
            return {"items": data}
        if isinstance(data, dict):
            return data
        return None
    except Exception as e:  # noqa: BLE001
        logger.warning("ai task failed: %s", e)
        return None


# ── JD 拆解 ────────────────────────────────────────────────
async def parse_jd_ai(jd_text: str, title: str | None = None) -> dict | None:
    user = prompts.JD_PARSE_USER.format(jd_text=jd_text[:12000])
    if title:
        user += f"\n\n（已知岗位名称：{title}，请优先采用）"
    data = await _json_chat(prompts.JD_PARSE_SYSTEM, user)
    if not data:
        return None
    hard = _str_list(data.get("hard_requirements"))
    soft = _str_list(data.get("soft_requirements"))
    risks = _str_list(data.get("risk_points"))
    summary = str(data.get("summary") or "").strip()
    if not (hard or soft or summary):
        return None
    return {
        "title": str(data.get("title") or "").strip() or None,
        "department": str(data.get("department") or "").strip() or None,
        "city": str(data.get("city") or "").strip() or None,
        "headcount": _to_int(data.get("headcount")),
        "salary_min": _to_float(data.get("salary_min")),
        "salary_max": _to_float(data.get("salary_max")),
        "salary_months": _to_int(data.get("salary_months")),
        "hard_requirements": hard,
        "soft_requirements": soft,
        "risk_points": risks,
        "summary": summary[:500],
        "must_ask": _str_list(data.get("suggested_questions") or data.get("must_ask"), limit=10),
        "category": str(data.get("category") or "").strip(),
        "headcount_reason": str(data.get("headcount_reason") or "").strip(),
    }


# ── 简历解析 / 打标签 ─────────────────────────────────────
async def parse_resume_ai(resume_text: str) -> dict | None:
    if not resume_text or not resume_text.strip():
        return None
    data = await _json_chat(
        prompts.RESUME_PARSE_SYSTEM,
        prompts.RESUME_PARSE_USER.format(resume_text=resume_text[:12000]),
    )
    if not data:
        return None
    tags = data.get("tags") or []
    norm_tags: list[dict[str, str]] = []
    if isinstance(tags, list):
        for t in tags:
            if isinstance(t, dict):
                k = str(t.get("key") or t.get("tag_key") or "skill").strip() or "skill"
                v = str(t.get("value") or t.get("tag_value") or "").strip()
                if v:
                    norm_tags.append({"key": k[:32], "value": v[:128]})
            elif isinstance(t, str) and t.strip():
                norm_tags.append({"key": "skill", "value": t.strip()[:128]})
    return {
        "name": (str(data.get("name")).strip() or None) if data.get("name") else None,
        "phone": (str(data.get("phone")).strip() or None) if data.get("phone") else None,
        "email": (str(data.get("email")).strip() or None) if data.get("email") else None,
        "gender": (str(data.get("gender")).strip() or None) if data.get("gender") else None,
        "city": (str(data.get("city")).strip() or None) if data.get("city") else None,
        "education": (str(data.get("education")).strip() or None) if data.get("education") else None,
        "school": (str(data.get("school")).strip() or None) if data.get("school") else None,
        "years_experience": _to_int(data.get("years_experience")),
        "current_company": (str(data.get("current_company")).strip() or None) if data.get("current_company") else None,
        "current_title": (str(data.get("current_title")).strip() or None) if data.get("current_title") else None,
        "current_salary": _to_float(data.get("salary_current") or data.get("current_salary")),
        "expected_salary": _to_float(data.get("salary_expected") or data.get("expected_salary")),
        "skills": _str_list(data.get("skills")),
        "industries": _str_list(data.get("industries")),
        "summary": str(data.get("summary") or "").strip()[:500],
        "tags": norm_tags,
        "stability_signals": _str_list(data.get("stability_signals")),
    }


# ── 主控 AI 早报 ───────────────────────────────────────────
async def master_daily_ai(applications: list[dict], events: list[dict]) -> dict | None:
    user = prompts.MASTER_DAILY_USER.format(
        applications_json=json.dumps(applications, ensure_ascii=False)[:12000],
        events_json=json.dumps(events, ensure_ascii=False)[:6000],
    )
    data = await _json_chat(prompts.MASTER_DAILY_SYSTEM, user)
    if not data:
        return None
    brief = str(data.get("daily_brief") or "").strip()
    if not brief:
        return None
    priority_order = data.get("priority_order") or []
    if not isinstance(priority_order, list):
        priority_order = []
    return {
        "daily_brief": brief[:4000],
        "priority_order": [x for x in priority_order if isinstance(x, (int, float))],
        "alerts": data.get("alerts") if isinstance(data.get("alerts"), list) else [],
        "suggestions": data.get("suggestions") if isinstance(data.get("suggestions"), list) else [],
    }


# ── 匹配打分 ───────────────────────────────────────────────
async def match_scoring_ai(job_profile: dict, candidates: list[dict]) -> list[dict] | None:
    user = prompts.MATCH_SCORING_USER.format(
        job_profile=json.dumps(job_profile, ensure_ascii=False)[:8000],
        candidates_json=json.dumps(candidates, ensure_ascii=False)[:12000],
    )
    try:
        data = await chat_json([
            {"role": "system", "content": prompts.MATCH_SCORING_SYSTEM + "\n\n请返回 JSON 对象：{\"items\": [...]}，items 为评分结果数组（每个元素含 candidate_id, match_score, match_reason, match_details, rank）。"},
            {"role": "user", "content": user},
        ])
    except Exception as e:  # noqa: BLE001
        logger.warning("match_scoring_ai failed: %s", e)
        return None
    if isinstance(data, dict):
        data = data.get("items") or data.get("results") or data.get("candidates") or []
    if not isinstance(data, list):
        return None
    out: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        out.append({
            "candidate_id": _to_int(item.get("candidate_id")),
            "match_score": _to_float(item.get("match_score")),
            "match_reason": str(item.get("match_reason") or "")[:1200],
            "match_details": item.get("match_details") if isinstance(item.get("match_details"), dict) else {},
            "rank": _to_int(item.get("rank")),
        })
    return out or None


# ── 谈薪建议 ───────────────────────────────────────────────
async def salary_advice_ai(payload: dict) -> dict | None:
    user = prompts.SALARY_ADVICE_USER.format(
        job_category=payload.get("job_category") or "",
        expected_salary=payload.get("expected_salary"),
        salary_min=payload.get("salary_min"),
        salary_max=payload.get("salary_max"),
        reference_json=json.dumps(payload.get("reference") or [], ensure_ascii=False)[:6000],
    )
    data = await _json_chat(prompts.SALARY_ADVICE_SYSTEM, user)
    if not data:
        return None
    return {
        "market_range": data.get("market_range") if isinstance(data.get("market_range"), list) else [],
        "recommended_range": data.get("recommended_range") if isinstance(data.get("recommended_range"), list) else [],
        "acceptance_probability": _to_float(data.get("acceptance_probability")),
        "analysis": str(data.get("analysis") or "").strip(),
        "strategy": str(data.get("strategy") or "").strip(),
        "reference_data": data.get("reference_data") if isinstance(data.get("reference_data"), list) else [],
    }


# ── 客户简报 ───────────────────────────────────────────────
async def client_briefing_ai(client: dict, history: list[dict]) -> dict | None:
    user = prompts.CLIENT_BRIEFING_USER.format(
        client_id=client.get("id"),
        client_name=client.get("name") or "",
        history_json=json.dumps(history, ensure_ascii=False)[:10000],
    )
    data = await _json_chat(prompts.CLIENT_BRIEFING_SYSTEM, user)
    if not data:
        return None
    return data


# ── 复盘报告 ───────────────────────────────────────────────
async def review_report_ai(application_id: int, events: list[dict], reference: list[dict]) -> dict | None:
    user = prompts.REVIEW_REPORT_USER.format(
        application_id=application_id,
        events_json=json.dumps(events, ensure_ascii=False)[:10000],
        reference_json=json.dumps(reference, ensure_ascii=False)[:6000],
    )
    data = await _json_chat(prompts.REVIEW_REPORT_SYSTEM, user)
    if not data:
        return None
    return data


# ── 面试提纲 ───────────────────────────────────────────────
INTERVIEW_OUTLINE_SYSTEM = """你是资深招聘顾问，为面试官准备一份可直接使用的结构化面试提纲。

请根据岗位画像与候选人背景，返回 JSON：
{
  "sections": [{"title": "环节名", "minutes": 10, "questions": ["问题1", "问题2"]}],
  "questions": ["核心问题（扁平列表，8-12个）"],
  "risk_checks": ["需要重点核实的风险点追问"]
}
要求：问题具体、可追问、结合候选人经历；总时长 45-60 分钟。"""


async def interview_outline_ai(candidate: dict, job: dict, focus: list[str]) -> dict | None:
    user = (
        "岗位信息：\n" + json.dumps(job, ensure_ascii=False)[:6000]
        + "\n\n候选人信息：\n" + json.dumps(candidate, ensure_ascii=False)[:6000]
        + "\n\n重点考察方向：" + ("、".join(focus) if focus else "综合考察")
    )
    data = await _json_chat(INTERVIEW_OUTLINE_SYSTEM, user)
    if not data:
        return None
    sections = data.get("sections") if isinstance(data.get("sections"), list) else []
    questions = _str_list(data.get("questions"), limit=20)
    if not questions and sections:
        for s in sections:
            if isinstance(s, dict):
                questions.extend(_str_list(s.get("questions")))
    if not questions:
        return None
    return {
        "sections": sections,
        "questions": questions,
        "risk_checks": _str_list(data.get("risk_checks"), limit=10),
    }


# ── 风险评估 ───────────────────────────────────────────────
async def risk_assessment_ai(candidate_tags: list, feedback: list, reference: list) -> dict | None:
    user = prompts.RISK_ASSESSMENT_USER.format(
        candidate_tags=json.dumps(candidate_tags, ensure_ascii=False)[:4000],
        feedback_json=json.dumps(feedback, ensure_ascii=False)[:4000],
        reference_json=json.dumps(reference, ensure_ascii=False)[:4000],
    )
    data = await _json_chat(prompts.RISK_ASSESSMENT_SYSTEM, user)
    if not data:
        return None
    return data


# ── 复盘报告叙述 ───────────────────────────────────────────
REPORT_NARRATIVE_SYSTEM = """你是招聘复盘分析师。根据岗位/客户维度的流程聚合数据，写一份简洁、有数字支撑的复盘。

返回 JSON：
{
  "overview": "80字以内的总览",
  "highlights": ["做得好的点"],
  "concerns": ["需要关注的问题"],
  "action_items": ["下一步可执行动作"],
  "lessons_learned": ["经验教训"],
  "ai_recommendations": ["对同岗位/同客户的建议"]
}
只根据给定数据陈述，不要编造未提供的数据。"""


async def report_narrative_ai(payload: dict) -> dict | None:
    data = await _json_chat(REPORT_NARRATIVE_SYSTEM, json.dumps(payload, ensure_ascii=False)[:14000])
    if not data:
        return None
    return {
        "overview": str(data.get("overview") or "").strip()[:800],
        "highlights": _str_list(data.get("highlights"), limit=8),
        "concerns": _str_list(data.get("concerns"), limit=8),
        "action_items": _str_list(data.get("action_items"), limit=8),
        "lessons_learned": _str_list(data.get("lessons_learned"), limit=8),
        "ai_recommendations": _str_list(data.get("ai_recommendations"), limit=8),
    }


# ── 面试反馈原文 → 结构化 ─────────────────────────────────
FEEDBACK_STRUCTURING_SYSTEM = """你是招聘顾问的面试记录整理助手。请把面试官/顾问的反馈原话整理成结构化 JSON，只依据原话，不要编造：
{
  "overall": "strong_pass | pass | weak_pass | pending | fail",
  "scores": {"technical": 1-5 或 null, "communication": 1-5 或 null, "experience_match": 1-5 或 null,
             "culture_fit": 1-5 或 null, "potential": 1-5 或 null, "stability": 1-5 或 null},
  "strengths": ["优势"],
  "concerns": ["顾虑"],
  "recommendation": "下一步建议（推进 / 加面 / 淘汰 / 谈薪等）"
}"""


async def structure_feedback_ai(raw_text: str) -> dict | None:
    if not raw_text or not raw_text.strip():
        return None
    data = await _json_chat(FEEDBACK_STRUCTURING_SYSTEM, "面试反馈原话：\n" + raw_text[:8000])
    if not data:
        return None
    overall = str(data.get("overall") or "pending").strip().lower()
    if overall not in ("strong_pass", "pass", "weak_pass", "pending", "fail"):
        overall = "pending"
    raw_scores = data.get("scores") if isinstance(data.get("scores"), dict) else {}
    scores: dict[str, int] = {}
    for k in ("technical", "communication", "experience_match", "culture_fit", "potential", "stability"):
        v = _to_int(raw_scores.get(k))
        if v is not None:
            scores[k] = max(1, min(5, v))
    return {
        "overall": overall,
        "scores": scores,
        "strengths": _str_list(data.get("strengths"), limit=12),
        "concerns": _str_list(data.get("concerns"), limit=12),
        "recommendation": str(data.get("recommendation") or "").strip()[:1000] or None,
    }
