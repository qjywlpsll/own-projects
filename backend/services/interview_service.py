"""面试管理服务（底座⑥）"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import Application, Interview
from backend.infra.exceptions import NotFoundError, StateError
from backend.schemas.common import PageResult, scope_clause, resolve_sort, write_memory_atom
from backend.schemas.interview import (
    InterviewCreate, InterviewUpdate, InterviewOut, InterviewDetail,
    InterviewListQuery, InterviewFeedback,
    FeedbackSubmitRequest, FeedbackSubmitResult,
    InterviewOutlineRequest, InterviewOutlineResult,
)
from backend.security.audit import write_audit

logger = logging.getLogger(__name__)


async def create_interview(
    db: AsyncSession, payload: InterviewCreate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> InterviewOut:
    app = await db.get(Application, payload.application_id)
    if not app:
        raise NotFoundError("推荐流程", payload.application_id)

    # 自动 round_num
    if payload.round_num is None:
        cnt = (await db.execute(
            select(func.count(Interview.id)).where(Interview.application_id == payload.application_id)
        )).scalar() or 0
        round_num = cnt + 1
    else:
        round_num = payload.round_num

    inv = Interview(
        application_id=payload.application_id,
        round_num=round_num,
        interviewer_name=payload.interviewer_name,
        interviewer_title=payload.interviewer_title,
        scheduled_at=payload.scheduled_at,
        location=payload.location,
        meeting_link=payload.meeting_link,
        status="scheduled",
    )
    db.add(inv)
    await db.flush()

    # 可选：把 application 推进到 interview_scheduled
    if payload.advance_application:
        from backend.services.application_service import advance_stage
        from backend.schemas.application import StageAdvanceRequest
        await advance_stage(db, payload.application_id,
                            StageAdvanceRequest(to_stage="interview_scheduled", reason="面试已排期"),
                            user_id=user_id, ip=ip)

    await write_audit(db, user_id, "create", "interview", inv.id,
                      {"application_id": payload.application_id, "round": round_num},
                      ip=ip, actor_type=actor_type)
    await write_memory_atom(db, entity_type="application", entity_id=payload.application_id,
                            atom_type="action", content=f"排面试第{round_num}轮",
                            source=actor_type, source_actor_id=user_id)
    await db.flush()
    return await _to_out(db, inv)


async def update_interview(
    db: AsyncSession, interview_id: int, payload: InterviewUpdate,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> InterviewOut:
    inv = await _get(db, interview_id)
    for k in ("round_num", "interviewer_name", "interviewer_title", "scheduled_at",
              "location", "meeting_link", "status"):
        v = getattr(payload, k, None)
        if v is not None:
            setattr(inv, k, v)
    await write_audit(db, user_id, "update", "interview", interview_id, {"status": inv.status}, ip=ip, actor_type=actor_type)
    await db.flush()
    return await _to_out(db, inv)


async def submit_feedback(
    db: AsyncSession, interview_id: int, req: FeedbackSubmitRequest,
    *, user_id: int, actor_type: str = "human", ip: str | None = None,
) -> FeedbackSubmitResult:
    inv = await _get(db, interview_id)
    fb = req.feedback
    # 只有面试官原话（未结构化）时，交给 AI 提取结构化反馈；失败则保持原样
    if fb is None and req.feedback_raw:
        try:
            from backend.ai.tasks import structure_feedback_ai
            from backend.schemas.interview import InterviewFeedback
            parsed_fb = await structure_feedback_ai(req.feedback_raw)
            if parsed_fb:
                fb = InterviewFeedback(**parsed_fb)
        except Exception as e:  # noqa: BLE001
            logger.warning("submit_feedback: AI structure failed (%s)", e)
    old_status = inv.status

    if fb:
        inv.feedback = fb.model_dump()
        inv.feedback_raw = req.feedback_raw
        if req.status is None:
            if fb.overall in ("pass", "strong_pass"):
                inv.status = "passed"
            elif fb.overall in ("fail", "weak_pass"):
                inv.status = "failed"
            else:
                inv.status = "completed"
        else:
            inv.status = req.status

    await db.flush()

    stage_changed = False
    app_stage = None
    if req.advance_application:
        from backend.services.application_service import advance_stage
        from backend.schemas.application import StageAdvanceRequest
        new_stage = None
        if inv.status in ("passed", "completed"):
            new_stage = "interview_passed"
        elif inv.status == "failed":
            new_stage = "failed"
        if new_stage:
            try:
                await advance_stage(db, inv.application_id,
                                    StageAdvanceRequest(to_stage=new_stage,
                                                        reason=f"面试第{inv.round_num}轮反馈：{inv.status}"),
                                    user_id=user_id, ip=ip)
                stage_changed = True
                app_stage = new_stage
            except StateError:
                pass

    memory_id = None
    if req.write_memory:
        avg = fb.scores.average() if fb and fb.scores else None
        content = f"面试第{inv.round_num}轮反馈: {fb.overall if fb else inv.status}" + (f" 均分{avg}" if avg else "")
        memory_id = await write_memory_atom(db, entity_type="application", entity_id=inv.application_id,
                                            atom_type="event", content=content,
                                            source=actor_type, source_actor_id=user_id)

    await write_audit(db, user_id, "update", "interview", interview_id,
                      {"status": old_status, "feedback_summary": fb.overall if fb else None},
                      ip=ip, actor_type=actor_type)
    return FeedbackSubmitResult(
        interview_id=interview_id,
        application_id=inv.application_id,
        status=inv.status or "scheduled",
        feedback=fb,
        avg_score=fb.scores.average() if fb else None,
        application_stage=app_stage,
        stage_changed=stage_changed,
        memory_atom_id=memory_id,
    )


async def get_interview(db: AsyncSession, interview_id: int) -> InterviewOut:
    return await _to_out(db, await _get(db, interview_id))


async def list_interviews(
    db: AsyncSession, query: InterviewListQuery,
    *, user_id: int, is_superuser: bool = False, data_scope: str = "all",
) -> PageResult[InterviewOut]:
    stmt = select(Interview)
    if query.application_id:
        stmt = stmt.where(Interview.application_id == query.application_id)
    if query.status:
        stmt = stmt.where(Interview.status == query.status)
    cnt_stmt = select(func.count(Interview.id))
    cnt_stmt = _reapply(cnt_stmt, stmt, Interview)
    order = resolve_sort(Interview, query.sort_by, query.sort_order, default="created_at")
    stmt = stmt.order_by(order).offset(query.offset).limit(query.limit)
    total = (await db.execute(cnt_stmt)).scalar() or 0
    rows = (await db.execute(stmt)).scalars().all()
    outs = [await _to_out(db, i) for i in rows]
    return PageResult.build(outs, total, query.page, query.page_size)


async def generate_outline(db: AsyncSession, req: InterviewOutlineRequest) -> InterviewOutlineResult:
    app_id = req.application_id
    if not app_id and req.interview_id:
        inv = await _get(db, req.interview_id or 0)
        app_id = inv.application_id
    if not app_id:
        raise NotFoundError("推荐流程", 0)
    app = await db.get(Application, app_id)
    if not app:
        raise NotFoundError("推荐流程", app_id)
    from backend.db.models import Candidate, CandidateTag, Job
    cand = await db.get(Candidate, app.candidate_id)
    job = await db.get(Job, app.job_id)
    tags = (await db.execute(
        select(CandidateTag).where(CandidateTag.candidate_id == app.candidate_id)
    )).scalars().all()
    cand_data = {
        "id": app.candidate_id, "name": cand.name if cand else "",
        "education": cand.education if cand else None, "school": cand.school if cand else None,
        "years_experience": cand.years_experience if cand else None,
        "current_company": cand.current_company if cand else None,
        "current_title": cand.current_title if cand else None,
        "expected_salary": cand.expected_salary if cand else None,
        "summary": cand.summary if cand else None,
        "tags": [{"key": t.tag_key, "value": t.tag_value} for t in tags],
    }
    job_data = {
        "id": app.job_id, "title": job.title if job else "",
        "city": job.city if job else None,
        "profile": job.profile if job else {},
        "jd_raw": (job.jd_raw if job else None),
        "salary_min": job.salary_min if job else None,
        "salary_max": job.salary_max if job else None,
    }
    sections: list[dict[str, Any]] = []
    questions: list[str] = []
    risk_checks: list[str] = []
    generated_by = "rule"
    if req.use_ai:
        try:
            from backend.ai.tasks import interview_outline_ai
            ai = await interview_outline_ai(cand_data, job_data, req.focus or [])
            if ai:
                sections = ai.get("sections") or []
                questions = ai.get("questions") or []
                risk_checks = ai.get("risk_checks") or []
                generated_by = "ai"
        except Exception as e:  # noqa: BLE001
            logger.warning("generate_outline: AI failed (%s)", e)
    if not questions:
        prof = (job.profile if job else None) or {}
        hard = prof.get("hard_requirements") or []
        risks = prof.get("risk_points") or []
        questions = [
            f"请结合最近 3 年经历，介绍一个你最主导的{job.title if job else '相关'}项目：你的角色、方案与结果。",
            "请说明你在团队协作/跨部门推进中的一次具体经历，遇到分歧如何解决？",
        ]
        for h in list(hard)[:4]:
            questions.append(f"关于「{h}」：请用一个真实案例说明你的掌握程度与最佳实践。")
        questions.append("你目前的薪资期望与到岗时间？手上还有哪些机会在推进？")
        risk_checks = [f"核实：{r}" for r in list(risks)[:3]] or ["核实在职状态、离职动机与到岗时间"]
        sections = [{"title": "综合面试", "minutes": 45, "questions": questions}]
    return InterviewOutlineResult(
        application_id=app_id, interview_id=req.interview_id,
        candidate_name=cand.name if cand else "", job_title=job.title if job else "",
        sections=sections, questions=questions, risk_checks=risk_checks,
        generated_by=generated_by,
    )


# ─── helpers ─────────────────────────────────────────────
async def _get(db: AsyncSession, interview_id: int) -> Interview:
    row = (await db.execute(select(Interview).where(Interview.id == interview_id))).scalar_one_or_none()
    if not row:
        raise NotFoundError("面试", interview_id)
    return row


async def _to_out(db: AsyncSession, inv: Interview) -> InterviewOut:
    return InterviewOut.model_validate(inv)


def _reapply(count_base: Any, filter_stmt: Any, model: Any) -> Any:
    if not hasattr(filter_stmt, "whereclause"):
        return count_base
    for clause in (filter_stmt.whereclause.operands if hasattr(filter_stmt.whereclause, "operands")
                   else [filter_stmt.whereclause]):
        if clause is not None and not isinstance(clause, bool):
            count_base = count_base.where(clause)
    return count_base
