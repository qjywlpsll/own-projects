"""岗位 / 岗位要求 / JD 拆解 Schema"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

JobStatus = Literal["open", "paused", "filled", "closed"]
RequirementCategory = Literal["hard", "soft", "risk"]


# ─────────────────────────────────────────────────────────────
# 岗位要求
# ─────────────────────────────────────────────────────────────
class JobRequirementCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: RequirementCategory = "hard"
    content: str = Field(..., min_length=1, max_length=2000)
    weight: float = Field(1.0, ge=0.0, le=10.0)
    is_must: bool = Field(False, description="是否一票否决项")

    @field_validator("content")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("要求内容不能为空")
        return v


class JobRequirementUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    category: RequirementCategory | None = None
    content: str | None = Field(None, min_length=1, max_length=2000)
    weight: float | None = Field(None, ge=0.0, le=10.0)
    is_must: bool | None = None


class JobRequirementOut(ORMModel):
    id: int
    job_id: int
    category: str
    content: str
    weight: float = 1.0
    is_must: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ─────────────────────────────────────────────────────────────
# 岗位
# ─────────────────────────────────────────────────────────────
class JobBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    client_id: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=256)
    department: str | None = Field(None, max_length=128)
    city: str | None = Field(None, max_length=64)
    headcount: int = Field(1, ge=1, le=999)
    status: JobStatus = "open"
    salary_min: float | None = Field(None, ge=0, description="月薪下限（元）")
    salary_max: float | None = Field(None, ge=0, description="月薪上限（元）")
    salary_months: int | None = Field(None, ge=1, le=24, description="几薪")
    jd_raw: str | None = Field(None, description="JD 原文")

    @field_validator("title")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("岗位名称不能为空")
        return v

    @field_validator("jd_raw")
    @classmethod
    def _strip_jd(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


class JobCreate(JobBase):
    profile: dict[str, Any] | None = Field(
        None, description="{hard_requirements:[], soft_requirements:[], risk_points:[], summary:''}"
    )
    requirements: list[JobRequirementCreate] = Field(default_factory=list, max_length=100)


class JobUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    client_id: int | None = Field(None, ge=1)
    title: str | None = Field(None, min_length=1, max_length=256)
    department: str | None = Field(None, max_length=128)
    city: str | None = Field(None, max_length=64)
    headcount: int | None = Field(None, ge=1, le=999)
    status: JobStatus | None = None
    salary_min: float | None = Field(None, ge=0)
    salary_max: float | None = Field(None, ge=0)
    salary_months: int | None = Field(None, ge=1, le=24)
    jd_raw: str | None = None
    profile: dict[str, Any] | None = None
    owner_id: int | None = None


class JobStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: JobStatus
    reason: str | None = Field(None, max_length=500)


class JobOut(ORMModel):
    id: int
    client_id: int
    client_name: str | None = Field(None, description="服务层填充")
    title: str
    department: str | None = None
    city: str | None = None
    headcount: int = 1
    status: str = "open"
    salary_min: float | None = None
    salary_max: float | None = None
    salary_months: int | None = None
    jd_raw: str | None = None
    profile: dict[str, Any] | None = None
    owner_id: int | None = None
    owner_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    requirement_count: int = Field(0, description="服务层填充")
    application_count: int = Field(0, description="服务层填充")
    hired_count: int = Field(0, description="已到 offer_accepted 及之后的人数")
    vector_status: str = Field("pending", description="向量入库状态（服务层填充）")


class JobDetail(JobOut):
    requirements: list[JobRequirementOut] = Field(default_factory=list)
    salary_advice: dict[str, Any] | None = None


class JobListQuery(PageParams):
    client_id: int | None = None
    status: JobStatus | None = None
    city: str | None = Field(None, max_length=64)
    department: str | None = Field(None, max_length=128)
    owner_id: int | None = None
    only_mine: bool = False
    salary_min: float | None = None
    salary_max: float | None = None


# ─────────────────────────────────────────────────────────────
# JD 拆解（底座②）
# ─────────────────────────────────────────────────────────────
class JDParseRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    jd_text: str = Field(..., min_length=10, description="JD 原文")
    title: str | None = Field(None, max_length=256, description="已知岗位名则传，减少 AI 猜错")
    client_id: int | None = Field(None, ge=1, description="带上可引用同类岗位历史画像")
    job_id: int | None = Field(None, ge=1, description="已有岗位则传，用于对照更新")
    use_ai: bool = Field(True, description="False 时只走规则抽取")
    persist: bool = Field(False, description="是否直接把拆解结果写回岗位")

    @field_validator("jd_text")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if len(v) < 10:
            raise ValueError("JD 内容太短，无法拆解")
        return v


class RequirementDraft(BaseModel):
    category: RequirementCategory = "hard"
    content: str
    weight: float = Field(1.0, ge=0.0, le=10.0)
    is_must: bool = False


class QuickCard(BaseModel):
    """速懂卡：让顾问 30 秒看懂这个岗位"""

    label: str = Field(..., description="卡片名，如 核心职责 / 技术栈 / 团队画像")
    content: str = ""


class JDParseResult(BaseModel):
    """底座②输出：JD → 结构化人才画像"""

    title: str | None = None
    department: str | None = None
    city: str | None = None
    headcount: int | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_months: int | None = None
    summary: str = Field("", description="岗位一句话画像")
    hard_requirements: list[str] = Field(default_factory=list)
    soft_requirements: list[str] = Field(default_factory=list)
    risk_points: list[str] = Field(default_factory=list)
    quick_cards: list[QuickCard] = Field(default_factory=list, description="速懂卡")
    must_ask: list[str] = Field(default_factory=list, description="必问清单（向客户确认）")
    suggested_keywords: list[str] = Field(default_factory=list, description="搜人关键词")
    requirements: list[RequirementDraft] = Field(default_factory=list, description="可直接入库的要求")
    generated_by: str = Field("rule", description="rule / ai")
    token_usage: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class JDSaveRequest(BaseModel):
    """把 JDParseResult 落库到岗位"""

    model_config = ConfigDict(extra="ignore")

    job_id: int = Field(..., ge=1)
    parsed: JDParseResult
    overwrite_requirements: bool = Field(True, description="True=清空旧要求后重写")
    update_profile: bool = True
    index_vectors: bool = Field(True, description="是否同步写 job_chunks 向量库")
