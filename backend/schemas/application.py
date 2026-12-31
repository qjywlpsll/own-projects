"""推荐流程 / 状态机 / 事件 Schema

13 态主线：
screening → intent_confirmed → recommended → interview_scheduled → interviewing
→ interview_passed → offer_pending → offer_sent → offer_accepted → onboarding
→ warranty → completed ；任意态 → failed / withdrawn
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

ApplicationStatus = Literal["active", "blocked", "frozen", "closed"]
ActorType = Literal["human", "ai_master", "ai_executor", "system"]
EventType = Literal["stage_change", "ai_action", "human_decision", "note", "exception", "retry", "status_change", "priority_change"]

STAGE_CODES: list[str] = [
    "screening",
    "intent_confirmed",
    "recommended",
    "interview_scheduled",
    "interviewing",
    "interview_passed",
    "offer_pending",
    "offer_sent",
    "offer_accepted",
    "onboarding",
    "warranty",
    "completed",
    "failed",
    "withdrawn",
]

STAGE_NAMES: dict[str, str] = {
    "screening": "简历筛选",
    "intent_confirmed": "意向确认",
    "recommended": "已推荐",
    "interview_scheduled": "面试已排期",
    "interviewing": "面试中",
    "interview_passed": "面试通过",
    "offer_pending": "Offer待定",
    "offer_sent": "Offer已发",
    "offer_accepted": "Offer已接受",
    "onboarding": "入职中",
    "warranty": "质保期",
    "completed": "已完成",
    "failed": "已失败",
    "withdrawn": "已撤回",
}

StageCode = Literal[
    "screening", "intent_confirmed", "recommended", "interview_scheduled", "interviewing",
    "interview_passed", "offer_pending", "offer_sent", "offer_accepted", "onboarding",
    "warranty", "completed", "failed", "withdrawn",
]


# ─────────────────────────────────────────────────────────────
# 事件
# ─────────────────────────────────────────────────────────────
class ApplicationEventCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_type: EventType = "note"
    content: str | None = Field(None, max_length=4000)
    actor_type: ActorType = "human"
    metadata: dict[str, Any] | None = Field(
        None, validation_alias=AliasChoices("event_metadata", "metadata")
    )
    from_stage: str | None = None
    to_stage: str | None = None


class ApplicationEventOut(ORMModel):
    id: int
    application_id: int
    event_type: str
    from_stage: str | None = None
    to_stage: str | None = None
    from_stage_name: str | None = Field(None, description="服务层填充中文名")
    to_stage_name: str | None = None
    actor_type: str = "human"
    actor_id: int | None = None
    actor_name: str | None = None
    content: str | None = None
    metadata: dict[str, Any] | None = None
    created_at: datetime | None = None


# ─────────────────────────────────────────────────────────────
# 推荐流程
# ─────────────────────────────────────────────────────────────
class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    candidate_id: int = Field(..., ge=1)
    job_id: int = Field(..., ge=1)
    stage: StageCode = Field("screening", description="初始阶段，一般 screening / recommended")
    match_score: float | None = Field(None, ge=0.0, le=100.0)
    match_reason: str | None = Field(None, max_length=4000)
    match_details: dict[str, Any] | None = None
    expected_salary: float | None = Field(None, ge=0)
    priority: Literal[0, 1, 2] = Field(0, description="0正常 1紧急 2客户催")
    notes: str | None = None
    source: str = Field("manual", max_length=32, description="manual / search / ai")


class ApplicationUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    match_score: float | None = Field(None, ge=0.0, le=100.0)
    match_reason: str | None = Field(None, max_length=4000)
    match_details: dict[str, Any] | None = None
    expected_salary: float | None = Field(None, ge=0)
    offered_salary: float | None = Field(None, ge=0)
    notes: str | None = None
    owner_id: int | None = None
    reason: str | None = Field(None, max_length=500, description="本次修改说明，写入事件流水")


class ApplicationStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: ApplicationStatus
    reason: str | None = Field(None, max_length=500)


class ApplicationPriorityUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    priority: Literal[0, 1, 2]
    reason: str | None = Field(None, max_length=500)


class StageAdvanceRequest(BaseModel):
    """状态机推进入参"""

    model_config = ConfigDict(extra="ignore")

    to_stage: StageCode
    reason: str | None = Field(None, max_length=2000, description="推进理由，写入事件与记忆")
    actor_type: ActorType = "human"
    metadata: dict[str, Any] | None = None
    force: bool = Field(False, description="True=允许跨阶段跳跃（仍拒绝进入非法阶段），需 application:write 权限")


class StageAdvanceResult(BaseModel):
    application_id: int
    from_stage: str
    to_stage: str
    from_stage_name: str = ""
    to_stage_name: str = ""
    allowed: bool = True
    forced: bool = False
    event_id: int | None = None
    side_effects: list[str] = Field(default_factory=list, description="连带动作，如 auto_create_warranty")
    next_stages: list[str] = Field(default_factory=list)
    need_human_decision: bool = Field(False, description="是否需要顾问介入")
    message: str = ""


class StageInfo(BaseModel):
    code: str
    name: str
    order: int
    is_terminal: bool = False
    next: list[str] = Field(default_factory=list)
    category: str = Field("", description="筛选/推荐/面试/Offer/入职/质保/终态")


class StageMachineOut(BaseModel):
    stages: list[StageInfo] = Field(default_factory=list)
    transitions: dict[str, list[str]] = Field(default_factory=dict)
    terminal: list[str] = Field(default_factory=list)
    statuses: list[str] = Field(default_factory=list)
    stage_names: dict[str, str] = Field(default_factory=dict)


class ApplicationOut(ORMModel):
    id: int
    candidate_id: int
    job_id: int
    owner_id: int | None = None
    owner_name: str | None = None
    stage: str = "screening"
    stage_name: str = Field("", description="中文阶段名（服务层填充）")
    status: str = "active"
    priority: int = 0
    priority_label: str = Field("正常", description="正常/紧急/客户催")
    match_score: float | None = None
    match_reason: str | None = None
    match_details: dict[str, Any] | None = None
    expected_salary: float | None = None
    offered_salary: float | None = None
    notes: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # 服务层填充的冗余展示字段
    candidate_name: str | None = None
    candidate_city: str | None = None
    candidate_title: str | None = None
    job_title: str | None = None
    client_id: int | None = None
    client_name: str | None = None
    days_in_stage: int = Field(0, description="当前阶段停留天数")
    next_stages: list[str] = Field(default_factory=list)
    interview_count: int = 0
    offer_count: int = 0
    has_warranty: bool = False


class ApplicationDetail(ApplicationOut):
    events: list[ApplicationEventOut] = Field(default_factory=list)
    interviews: list[dict[str, Any]] = Field(default_factory=list)
    offers: list[dict[str, Any]] = Field(default_factory=list)
    warranty: dict[str, Any] | None = None
    candidate: dict[str, Any] | None = None
    job: dict[str, Any] | None = None


class ApplicationListQuery(PageParams):
    stage: StageCode | None = None
    stages: list[StageCode] | None = Field(None, description="多阶段筛选（看板列）")
    status: ApplicationStatus | None = None
    priority: Literal[0, 1, 2] | None = None
    job_id: int | None = None
    client_id: int | None = None
    candidate_id: int | None = None
    owner_id: int | None = None
    only_mine: bool = False
    days_stuck_min: int | None = Field(None, ge=0, description="在当前阶段停留 ≥ N 天")
    has_risk: bool | None = Field(None, description="True=只看 blocked/frozen 或卡住的")
    isolation_client_id: int | None = Field(None, ge=1, description="代表客户查看时强制简历隔离")
    date_from: datetime | None = None
    date_to: datetime | None = None


class ApplicationStageStat(BaseModel):
    stage: str
    stage_name: str = ""
    count: int = 0
    oldest_days: int = Field(0, description="该阶段最久停留天数")
    priority2_count: int = Field(0, description="客户催的数量")


class ApplicationBoardOut(BaseModel):
    """流程看板"""

    total: int = 0
    active: int = 0
    blocked: int = 0
    frozen: int = 0
    closed: int = 0
    need_attention: int = Field(0, description="卡住/客户催的总数")
    stages: list[ApplicationStageStat] = Field(default_factory=list)
    columns: dict[str, list[ApplicationOut]] = Field(default_factory=dict, description="看板列数据")
    generated_at: datetime | None = None


class ApplicationTimelineItem(BaseModel):
    id: int
    at: datetime | None = None
    event_type: str = ""
    title: str = ""
    content: str | None = None
    actor_type: str = "system"
    actor_name: str | None = None
    from_stage: str | None = None
    to_stage: str | None = None
