"""面试管理 Schema（底座⑥）"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

InterviewStatus = Literal["scheduled", "started", "completed", "cancelled", "no_show", "passed", "failed"]
FeedbackOverall = Literal["pass", "fail", "pending", "strong_pass", "weak_pass"]


class InterviewScores(BaseModel):
    """面试打分（1-5）"""

    model_config = ConfigDict(extra="ignore")

    technical: int | None = Field(None, ge=1, le=5, description="技术能力")
    communication: int | None = Field(None, ge=1, le=5, description="沟通表达")
    experience_match: int | None = Field(None, ge=1, le=5, description="经验匹配度")
    culture_fit: int | None = Field(None, ge=1, le=5, description="文化契合")
    potential: int | None = Field(None, ge=1, le=5, description="潜力")
    stability: int | None = Field(None, ge=1, le=5, description="稳定性")

    def average(self) -> float | None:
        vals = [v for v in (self.technical, self.communication, self.experience_match,
                            self.culture_fit, self.potential, self.stability) if v is not None]
        return round(sum(vals) / len(vals), 2) if vals else None


class InterviewFeedback(BaseModel):
    """结构化面试反馈"""

    model_config = ConfigDict(extra="ignore")

    overall: FeedbackOverall = Field("pending", description="总体结论")
    scores: InterviewScores = Field(default_factory=InterviewScores)
    strengths: list[str] = Field(default_factory=list, max_length=30)
    concerns: list[str] = Field(default_factory=list, max_length=30)
    recommendation: str | None = Field(None, max_length=1000, description="下一步建议：推进/淘汰/加面")
    next_round_suggested: bool | None = Field(None, description="是否建议下一轮")
    salary_signal: str | None = Field(None, max_length=256, description="薪资相关的反馈信号")
    notes: str | None = Field(None, max_length=4000)

    @field_validator("strengths", "concerns")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        out = []
        for s in v or []:
            s = (s or "").strip()
            if s:
                out.append(s[:500])
        return out


class InterviewCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    application_id: int = Field(..., ge=1)
    round_num: int | None = Field(None, ge=1, le=20, description="空=自动取当前最大轮次+1")
    interviewer_name: str | None = Field(None, max_length=64)
    interviewer_title: str | None = Field(None, max_length=64)
    scheduled_at: datetime | None = Field(None, description="面试时间（UTC 或带时区）")
    location: str | None = Field(None, max_length=256)
    meeting_link: str | None = Field(None, max_length=512)
    interview_type: str = Field("onsite", max_length=32, description="onsite/video/phone")
    outline: str | None = Field(None, max_length=4000, description="面试提纲（AI 生成或人工）")
    advance_application: bool = Field(True, description="是否自动把流程推到 interview_scheduled")
    notify_candidate: bool = Field(False, description="是否发送候选人提醒（占位，由 AI 层执行）")


class InterviewUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    round_num: int | None = Field(None, ge=1, le=20)
    interviewer_name: str | None = Field(None, max_length=64)
    interviewer_title: str | None = Field(None, max_length=64)
    scheduled_at: datetime | None = None
    location: str | None = Field(None, max_length=256)
    meeting_link: str | None = Field(None, max_length=512)
    status: InterviewStatus | None = None
    outline: str | None = Field(None, max_length=4000)
    reason: str | None = Field(None, max_length=500)


class FeedbackSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    feedback: InterviewFeedback | None = None
    feedback_raw: str | None = Field(None, max_length=20000, description="客户/面试官原话，未结构化")
    status: InterviewStatus | None = Field(None, description="空=按 feedback.overall 自动推断")
    advance_application: bool = Field(True, description="是否按结论推进流程状态机")
    write_memory: bool = Field(True, description="是否写记忆原子 + feedback_patterns 向量")


class FeedbackSubmitResult(BaseModel):
    interview_id: int
    application_id: int
    status: str
    feedback: InterviewFeedback | None = None
    avg_score: float | None = None
    application_stage: str | None = None
    stage_changed: bool = False
    stage_change: dict[str, Any] | None = None
    vector_indexed: bool = False
    memory_atom_id: int | None = None
    next_actions: list[str] = Field(default_factory=list)


class InterviewOut(ORMModel):
    id: int
    application_id: int
    round_num: int = 1
    interviewer_name: str | None = None
    interviewer_title: str | None = None
    scheduled_at: datetime | None = None
    location: str | None = None
    meeting_link: str | None = None
    status: str = "scheduled"
    feedback: dict[str, Any] | None = None
    feedback_raw: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # 服务层填充
    candidate_id: int | None = None
    candidate_name: str | None = None
    job_id: int | None = None
    job_title: str | None = None
    client_id: int | None = None
    client_name: str | None = None
    application_stage: str | None = None
    outline: str | None = None
    interview_type: str = "onsite"
    avg_score: float | None = None
    hours_until: float | None = Field(None, description="距面试开始的小时数，负数=已开始")


class InterviewDetail(InterviewOut):
    events: list[dict[str, Any]] = Field(default_factory=list)


class InterviewListQuery(PageParams):
    application_id: int | None = None
    candidate_id: int | None = None
    job_id: int | None = None
    client_id: int | None = None
    status: InterviewStatus | None = None
    round_num: int | None = Field(None, ge=1, le=20)
    interviewer_name: str | None = Field(None, max_length=64)
    date_from: datetime | None = None
    date_to: datetime | None = None
    upcoming_hours: int | None = Field(None, ge=1, le=720, description="只看未来 N 小时内的面试")
    isolation_client_id: int | None = Field(None, ge=1)


class InterviewOutlineRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    interview_id: int | None = Field(None, ge=1)
    application_id: int | None = Field(None, ge=1)
    focus: list[str] = Field(default_factory=list, max_length=10, description="重点考察方向")
    use_ai: bool = True


class InterviewOutlineResult(BaseModel):
    application_id: int | None = None
    interview_id: int | None = None
    candidate_name: str = ""
    job_title: str = ""
    sections: list[dict[str, Any]] = Field(default_factory=list, description="[{title, questions:[], minutes}]")
    questions: list[str] = Field(default_factory=list)
    risk_checks: list[str] = Field(default_factory=list, description="针对风险点的追问")
    generated_by: str = "rule"


class InterviewReminder(BaseModel):
    """面试提醒"""

    interview_id: int
    application_id: int
    candidate_name: str = ""
    job_title: str = ""
    client_name: str = ""
    scheduled_at: datetime | None = None
    hours_until: float | None = None
    round_num: int = 1
    status: str = "scheduled"
    level: str = Field("normal", description="normal / soon(24h内) / overdue")
    message: str = ""
