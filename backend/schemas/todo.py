"""待办引擎 Schema

六大分类：
- pending_screen   待简历筛选
- pending_interview 待面试推进
- pending_offer    待Offer确认
- pending_onboard  待入职确认
- pending_warranty 待质保推进
- pending_payment  待回款推进

待办不落表，每次从 applications 实时计算。dismiss_todo 写 memory_atom 标记已办。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.common import ORMModel, PageParams

TodoCategory = Literal[
    "pending_screen", "pending_interview", "pending_offer",
    "pending_onboard", "pending_warranty", "pending_payment",
]

CATEGORY_LABELS: dict[str, str] = {
    "pending_screen": "待简历筛选",
    "pending_interview": "待面试推进",
    "pending_offer": "待Offer确认",
    "pending_onboard": "待入职确认",
    "pending_warranty": "待质保推进",
    "pending_payment": "待回款推进",
}

# 每分类对应的 application.stage 范围
CATEGORY_STAGES: dict[str, list[str]] = {
    "pending_screen": ["screening", "intent_confirmed"],
    "pending_interview": ["recommended", "interview_scheduled", "interviewing", "interview_passed"],
    "pending_offer": ["offer_pending", "offer_sent"],
    "pending_onboard": ["offer_accepted", "onboarding"],
    "pending_warranty": ["warranty"],
    "pending_payment": ["warranty", "completed"],
}

CATEGORY_ORDER: list[str] = [
    "pending_screen", "pending_interview", "pending_offer",
    "pending_onboard", "pending_warranty", "pending_payment",
]


class TodoItem(BaseModel):
    """单条待办"""

    id: str = Field("", description="{application_id}_{category}，唯一标识")
    category: str = ""
    category_label: str = ""
    title: str = ""
    description: str = ""
    application_id: int = 0
    candidate_id: int = 0
    candidate_name: str = ""
    job_id: int = 0
    job_title: str = ""
    client_id: int = 0
    client_name: str = ""
    stage: str = ""
    stage_name: str = ""
    priority: int = 0
    priority_label: str = "正常"
    days_in_stage: int = 0
    urgency_score: int = Field(0, description="急迫度 0-100")
    reason: str = ""
    suggested_action: str = ""
    action: str = ""
    due_at: datetime | None = Field(None, description="建议完成时间")
    is_done: bool = False
    dismissed_at: datetime | None = None
    created_at: datetime | None = None


class TodoGroup(BaseModel):
    """按分类分组的待办"""

    category: str = ""
    label: str = ""
    count: int = 0
    urgency_count: int = Field(0, description="urgent + high 的条数")
    items: list[TodoItem] = Field(default_factory=list)


class WeeklyTodos(BaseModel):
    """一周待办总览"""

    generated_at: datetime | None = None
    week_start: datetime | None = None
    week_end: datetime | None = None
    total: int = 0
    active: int = Field(0, description="未办")
    dismissed: int = 0
    groups: list[TodoGroup] = Field(default_factory=list)
    summary: str = Field("", description="主控AI早报风格自然语言总结")
    top_3: list[TodoItem] = Field(default_factory=list, description="最紧急的三条")
    need_attention: list[TodoItem] = Field(default_factory=list, description="客户催/高风险的")


class TodoGenerateRequest(BaseModel):
    """生成/刷新待办"""

    model_config = ConfigDict(extra="ignore")

    user_id: int | None = Field(None, ge=1)
    week_start: datetime | None = None
    categories: list[TodoCategory] | None = Field(None, description="只生成指定分类")
    generate_summary: bool = Field(True, description="是否生成 AI 总结")
    token_budget: int = Field(6000, ge=1000, le=20000)


class DismissTodoRequest(BaseModel):
    """标记待办已办"""

    model_config = ConfigDict(extra="ignore")

    todo_id: str = Field(..., description="{application_id}_{category}")
    reason: str | None = Field(None, max_length=500)
    write_memory: bool = True


class ReprioritizeRequest(BaseModel):
    """动态重排优先级"""

    model_config = ConfigDict(extra="ignore")

    todos: list[TodoItem] | None = Field(None, description="要重排的待办列表；空=实时生成")
    user_id: int | None = None
    limit: int = Field(20, ge=1, le=200)
    factor_customer_push: float = Field(2.0, ge=0.0, description="客户催权重倍数")
    factor_days_stuck: float = Field(1.0, ge=0.0, description="卡太久日权重")
    factor_imminent: float = Field(1.5, ge=0.0, description="即将到期权重")


class ReprioritizeResult(BaseModel):
    items: list[TodoItem] = Field(default_factory=list)
    changed: int = 0
    new_top: TodoItem | None = None
    scores: dict[str, int] = Field(default_factory=dict, description="{todo_id: new_score}")


class TodoQuery(PageParams):
    category: TodoCategory | None = None
    categories: list[TodoCategory] | None = None
    application_id: int | None = None
    candidate_id: int | None = None
    job_id: int | None = None
    client_id: int | None = None
    only_urgent: bool = Field(False, description="只看 urgency_score >= 60")
    include_done: bool = False
    isolation_client_id: int | None = Field(None, ge=1)


class TodoStats(BaseModel):
    """待办统计"""

    total: int = 0
    active: int = 0
    dismissed: int = 0
    by_category: dict[str, int] = Field(default_factory=dict)
    urgency_dist: dict[str, int] = Field(default_factory=dict, description="low/mid/high/urgent 分布")
    oldest_age_days: int = 0
    generated_at: datetime | None = None