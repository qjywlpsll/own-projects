"""客户 / 联系人 / 客户画像 Schema"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

ClientStatus = Literal["active", "paused", "closed"]


# ─────────────────────────────────────────────────────────────
# 联系人
# ─────────────────────────────────────────────────────────────
class ClientContactBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1, max_length=64)
    title: str | None = Field(None, max_length=64, description="职位")
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=128)
    wechat: str | None = Field(None, max_length=64)
    is_primary: bool = False
    notes: str | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("联系人姓名不能为空")
        return v


class ClientContactCreate(ClientContactBase):
    pass


class ClientContactUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(None, max_length=64)
    title: str | None = Field(None, max_length=64)
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=128)
    wechat: str | None = Field(None, max_length=64)
    is_primary: bool | None = None
    notes: str | None = None


class ClientContactOut(ORMModel):
    id: int
    client_id: int
    name: str
    title: str | None = None
    phone: str | None = None
    email: str | None = None
    wechat: str | None = None
    is_primary: bool = False
    notes: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ─────────────────────────────────────────────────────────────
# 客户
# ─────────────────────────────────────────────────────────────
class ClientBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1, max_length=256)
    industry: str | None = Field(None, max_length=128)
    scale: str | None = Field(None, max_length=64, description="人数规模，如 500-1000人")
    city: str | None = Field(None, max_length=64)
    address: str | None = None
    website: str | None = Field(None, max_length=256)
    description: str | None = None
    status: ClientStatus = "active"

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("客户名称不能为空")
        return v


class ClientCreate(ClientBase):
    contacts: list[ClientContactCreate] = Field(default_factory=list, max_length=50)
    profile_summary: str | None = None
    profile_tags: dict[str, Any] | None = None


class ClientUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(None, min_length=1, max_length=256)
    industry: str | None = Field(None, max_length=128)
    scale: str | None = Field(None, max_length=64)
    city: str | None = Field(None, max_length=64)
    address: str | None = None
    website: str | None = Field(None, max_length=256)
    description: str | None = None
    status: ClientStatus | None = None
    profile_summary: str | None = None
    profile_tags: dict[str, Any] | None = None
    owner_id: int | None = None
    contacts: list[ClientContactCreate] | None = None


class ClientOut(ORMModel):
    id: int
    name: str
    industry: str | None = None
    scale: str | None = None
    city: str | None = None
    address: str | None = None
    website: str | None = None
    description: str | None = None
    status: str = "active"
    owner_id: int | None = None
    owner_name: str | None = Field(None, description="归属顾问（服务层填充）")
    profile_summary: str | None = None
    profile_tags: dict[str, Any] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    job_count: int = Field(0, description="岗位数（服务层填充）")
    open_job_count: int = Field(0, description="进行中岗位数（服务层填充）")
    application_count: int = Field(0, description="推荐流程数（服务层填充）")
    contact_count: int = Field(0, description="联系人数（服务层填充）")


class ClientJobBrief(BaseModel):
    id: int
    title: str
    status: str = "open"
    city: str | None = None
    headcount: int = 1
    salary_min: float | None = None
    salary_max: float | None = None
    application_count: int = 0


class ClientDetail(ClientOut):
    contacts: list[ClientContactOut] = Field(default_factory=list)
    jobs: list[ClientJobBrief] = Field(default_factory=list)


class ClientListQuery(PageParams):
    status: ClientStatus | None = None
    industry: str | None = Field(None, max_length=128)
    city: str | None = Field(None, max_length=64)
    owner_id: int | None = None
    only_mine: bool = Field(False, description="只看自己名下客户")


# ─────────────────────────────────────────────────────────────
# 查重 / 画像 / 简报
# ─────────────────────────────────────────────────────────────
class ClientDuplicateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1, max_length=256)
    industry: str | None = Field(None, max_length=128)
    city: str | None = Field(None, max_length=64)


class ClientDuplicateMatch(BaseModel):
    id: int
    name: str
    industry: str | None = None
    city: str | None = None
    status: str = "active"
    similarity: float = Field(0.0, ge=0.0, le=1.0, description="名称相似度 0-1")
    matched_on: list[str] = Field(default_factory=list, description="命中依据，如 exact/normalized/fuzzy")


class ClientDuplicateResult(BaseModel):
    is_duplicate: bool = False
    matches: list[ClientDuplicateMatch] = Field(default_factory=list)
    checked_name: str = ""


class ClientProfileResult(BaseModel):
    """客户画像（AI 生成 + 人确认）"""

    client_id: int
    summary: str = ""
    tags: dict[str, Any] = Field(default_factory=dict)
    cooperation: dict[str, Any] = Field(default_factory=dict, description="合作历史统计")
    risks: list[str] = Field(default_factory=list)
    generated_by: str = "rule"
    generated_at: datetime | None = None


class ClientProfileRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    use_ai: bool = Field(True, description="False 时只走规则聚合，不调 LLM")
    persist: bool = Field(True, description="是否写回 client.profile_summary / profile_tags")


class ClientBriefing(BaseModel):
    """见客户前的一页简报（九步流程第 1 步）"""

    client_id: int
    client_name: str = ""
    industry: str | None = None
    scale: str | None = None
    city: str | None = None
    status: str = "active"
    profile_summary: str | None = None
    primary_contact: ClientContactOut | None = None
    contacts: list[ClientContactOut] = Field(default_factory=list)

    cooperation: dict[str, Any] = Field(default_factory=dict)
    open_jobs: list[ClientJobBrief] = Field(default_factory=list)
    job_history: list[ClientJobBrief] = Field(default_factory=list)
    funnel: dict[str, int] = Field(default_factory=dict, description="各 stage 数量")
    salary_bands: list[dict[str, Any]] = Field(default_factory=list, description="同类岗位成交薪资区间")
    channel_effect: list[dict[str, Any]] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    memories: list[dict[str, Any]] = Field(default_factory=list, description="相关记忆原子摘要")
    suggestions: list[str] = Field(default_factory=list, description="本次拜访建议")
    generated_at: datetime | None = None
