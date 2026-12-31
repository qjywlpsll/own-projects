"""Offer 管理 Schema（底座⑦）"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

OfferStatus = Literal["draft", "sent", "accepted", "rejected", "withdrawn", "expired", "negotiating", "modified"]


class SalaryBreakdown(BaseModel):
    """薪资结构"""

    model_config = ConfigDict(extra="ignore")

    base: float | None = Field(None, ge=0, description="基本月薪（元）")
    months: int | None = Field(None, ge=1, le=24, description="几薪")
    annual_base: float | None = Field(None, ge=0, description="年包基数（=base×months，自动算）")
    bonus: float | None = Field(None, ge=0, description="年终奖/绩效奖金")
    equity: str | None = Field(None, max_length=256, description="期权/股票")
    benefits: list[str] = Field(default_factory=list, description="福利清单")
    allowance: float | None = Field(None, ge=0, description="补贴月额")
    other: float | None = Field(None, ge=0)
    total_annual: float | None = Field(None, ge=0, description="年包总包（自动算）")
    notes: str | None = None


class OfferCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    application_id: int = Field(..., ge=1)
    salary_base: float | None = Field(None, ge=0)
    salary_months: int | None = Field(None, ge=1, le=24)
    bonus: float | None = Field(None, ge=0)
    equity: str | None = Field(None, max_length=256)
    benefits: str | None = Field(None, max_length=2000, description="福利文字描述")
    start_date: datetime | None = Field(None, description="预计入职日")
    notes: str | None = Field(None, max_length=4000)
    status: OfferStatus = Field("draft", description="初始一般为 draft 或 sent")
    advance_application: bool = Field(True, description="创建时自动把流程推到 offer_pending")
    sent_at: datetime | None = None
    responded_at: datetime | None = None


class OfferUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    salary_base: float | None = Field(None, ge=0)
    salary_months: int | None = Field(None, ge=1, le=24)
    bonus: float | None = Field(None, ge=0)
    equity: str | None = Field(None, max_length=256)
    benefits: str | None = Field(None, max_length=2000)
    start_date: datetime | None = None
    status: OfferStatus | None = None
    notes: str | None = Field(None, max_length=4000)
    reason: str | None = Field(None, max_length=500, description="修改原因，写入事件与记忆")
    sent_at: datetime | None = None
    responded_at: datetime | None = None


class OfferStatusSetRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: OfferStatus
    reason: str | None = Field(None, max_length=2000)
    advance_application: bool = True
    write_memory: bool = True


class OfferStatusSetResult(BaseModel):
    offer_id: int
    application_id: int
    from_status: str | None = None
    to_status: str
    version: int = 1
    application_stage_changed: bool = False
    application_stage: str | None = None
    memory_atom_id: int | None = None
    side_effects: list[str] = Field(default_factory=list)


class OfferOut(ORMModel):
    id: int
    application_id: int
    version: int = 1
    salary_base: float | None = None
    salary_months: int | None = None
    bonus: float | None = None
    equity: str | None = None
    benefits: str | None = None
    start_date: datetime | None = None
    status: str = "draft"
    sent_at: datetime | None = None
    responded_at: datetime | None = None
    notes: str | None = None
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
    previous_version_id: int | None = Field(None, description="上一版 offer_id")
    previous_salary_base: float | None = Field(None, description="上一版月薪")
    salary_breakdown: SalaryBreakdown | None = Field(None, description="薪资结构拆解")


class OfferDetail(OfferOut):
    events: list[dict[str, Any]] = Field(default_factory=list)


class OfferListQuery(PageParams):
    application_id: int | None = None
    candidate_id: int | None = None
    job_id: int | None = None
    client_id: int | None = None
    status: OfferStatus | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    isolation_client_id: int | None = Field(None, ge=1)


class SalaryAdviceRequest(BaseModel):
    """AI 薪资建议（谈薪前查询）"""

    model_config = ConfigDict(extra="ignore")

    application_id: int = Field(..., ge=1)
    use_ai: bool = True
    token_budget: int = Field(8000, ge=1000, le=30000)


class SalaryAdviceResult(BaseModel):
    application_id: int
    candidate_name: str = ""
    job_title: str = ""
    client_name: str = ""

    candidate_on_resume: float | None = Field(None, description="简历上写的期望")
    client_budget: dict[str, Any] = Field(default_factory=dict, description="{min, max}")
    market_band: dict[str, Any] = Field(default_factory=dict, description="同类岗位成交区间 {p25, p50, p75}")
    historical_deals: list[dict[str, Any]] = Field(default_factory=list, description="本客户/本公司历史成交数据")
    recommended_range: dict[str, Any] = Field(default_factory=dict, description="{low, optimal, ceiling}")
    acceptance_probability: float | None = Field(None, description="候选人接受概率 0-1")
    negotiation_tips: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    memory_based_on: list[dict[str, Any]] = Field(default_factory=list, description="引用的记忆原子摘要")
    generated_by: str = "rule"
    generated_at: datetime | None = None