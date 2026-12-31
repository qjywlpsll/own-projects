"""候选人 / 简历 / 标签 Schema

⚠ 简历隔离：所有涉及候选人可见性的查询必须携带 isolation_client_id，
   服务层会强制注入 ``purchased_by_client_id = :cid OR purchased_by_client_id IS NULL``。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

CandidateStatus = Literal["active", "placed", "blacklist"]
TagSource = Literal["ai", "human", "system"]


# ─────────────────────────────────────────────────────────────
# 标签
# ─────────────────────────────────────────────────────────────
class CandidateTagCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tag_key: str = Field(..., min_length=1, max_length=64, description="skill / industry / stability ...")
    tag_value: str = Field(..., min_length=1, max_length=256)
    confidence: float = Field(1.0, ge=0.0, le=1.0)
    source: TagSource = "human"
    confirmed_by_human: bool = False

    @field_validator("tag_key", "tag_value")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("标签键值不能为空")
        return v


class CandidateTagUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tag_value: str | None = Field(None, min_length=1, max_length=256)
    confidence: float | None = Field(None, ge=0.0, le=1.0)
    source: TagSource | None = None
    confirmed_by_human: bool | None = None


class CandidateTagOut(ORMModel):
    id: int
    candidate_id: int
    tag_key: str
    tag_value: str
    confidence: float = 1.0
    source: str = "ai"
    confirmed_by_human: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ─────────────────────────────────────────────────────────────
# 简历文件
# ─────────────────────────────────────────────────────────────
class ResumeFileOut(ORMModel):
    id: int
    candidate_id: int
    file_name: str
    file_path: str | None = None
    file_hash: str
    file_size: int = 0
    mime_type: str | None = None
    parse_status: str = "pending"
    parsed_at: datetime | None = None
    vector_status: str = "pending"
    purchased_by_client_id: int | None = None
    created_at: datetime | None = None
    text_preview: str | None = Field(None, description="正文前 500 字（服务层填充）")


class ResumeSection(BaseModel):
    section: str
    content: str = ""


class ResumeParseResult(BaseModel):
    """简历解析结果（规则抽取，AI 可用时增强）"""

    name: str | None = None
    phone: str | None = None
    email: str | None = None
    gender: str | None = None
    city: str | None = None
    birth_date: date | None = None
    education: str | None = None
    school: str | None = None
    major: str | None = None
    years_experience: int | None = None
    current_company: str | None = None
    current_title: str | None = None
    current_salary: float | None = None
    expected_salary: float | None = None
    skills: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    companies: list[str] = Field(default_factory=list, description="履历公司列表")
    summary: str = Field("", description="AI 摘要，规则模式下为空")
    sections: list[ResumeSection] = Field(default_factory=list)
    text_length: int = 0
    generated_by: str = "rule"
    warnings: list[str] = Field(default_factory=list)


class ResumeUploadResult(BaseModel):
    """上传简历接口返回"""

    candidate_id: int
    resume_file_id: int
    is_new_candidate: bool = True
    is_new_file: bool = True
    duplicate_of: int | None = Field(None, description="命中重复时对应的 resume_file_id")
    file_hash: str = ""
    file_name: str = ""
    file_size: int = 0
    parse_status: str = "pending"
    parsed: ResumeParseResult | None = None
    tags: list[CandidateTagOut] = Field(default_factory=list)
    vector_status: str = "pending"
    purchased_by_client_id: int | None = None
    warnings: list[str] = Field(default_factory=list)


class ResumeUploadOptions(BaseModel):
    """上传简历时的可选参数（form 字段）"""

    model_config = ConfigDict(extra="ignore")

    candidate_id: int | None = Field(None, ge=1, description="已有候选人则挂到其名下")
    purchased_by_client_id: int | None = Field(None, ge=1, description="哪个客户购买的简历，空=自有渠道")
    source_channel: str | None = Field(None, max_length=64)
    name: str | None = Field(None, max_length=64, description="文件名解析不出姓名时手工指定")
    auto_tag: bool = True
    index_vectors: bool = True
    use_ai: bool = True
    strict_dedup: bool = Field(False, description="True=同 hash 文件直接报 DuplicateError")


# ─────────────────────────────────────────────────────────────
# 候选人
# ─────────────────────────────────────────────────────────────
class CandidateBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1, max_length=64)
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=128)
    gender: str | None = Field(None, max_length=8)
    birth_date: date | None = None
    city: str | None = Field(None, max_length=64)
    current_company: str | None = Field(None, max_length=128)
    current_title: str | None = Field(None, max_length=128)
    years_experience: int | None = Field(None, ge=0, le=60)
    education: str | None = Field(None, max_length=32)
    school: str | None = Field(None, max_length=128)
    current_salary: float | None = Field(None, ge=0)
    expected_salary: float | None = Field(None, ge=0)
    status: CandidateStatus = "active"
    source_channel: str | None = Field(None, max_length=64)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("候选人姓名不能为空")
        return v

    @field_validator("phone")
    @classmethod
    def _strip_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = re.sub(r"[\s\-()（）+]", "", v)
        return v or None


class CandidateCreate(CandidateBase):
    purchased_by_client_id: int | None = Field(None, ge=1, description="简历归属客户，空=自有渠道")
    summary: str | None = None
    tags: list[CandidateTagCreate] = Field(default_factory=list, max_length=100)


class CandidateUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(None, min_length=1, max_length=64)
    phone: str | None = Field(None, max_length=32)
    email: str | None = Field(None, max_length=128)
    gender: str | None = Field(None, max_length=8)
    birth_date: date | None = None
    city: str | None = Field(None, max_length=64)
    current_company: str | None = Field(None, max_length=128)
    current_title: str | None = Field(None, max_length=128)
    years_experience: int | None = Field(None, ge=0, le=60)
    education: str | None = Field(None, max_length=32)
    school: str | None = Field(None, max_length=128)
    current_salary: float | None = Field(None, ge=0)
    expected_salary: float | None = Field(None, ge=0)
    status: CandidateStatus | None = None
    source_channel: str | None = Field(None, max_length=64)
    summary: str | None = None
    owner_id: int | None = None
    purchased_by_client_id: int | None = Field(None, ge=1)


class CandidateOut(ORMModel):
    id: int
    name: str
    phone: str | None = None
    email: str | None = None
    gender: str | None = None
    birth_date: date | None = None
    city: str | None = None
    current_company: str | None = None
    current_title: str | None = None
    years_experience: int | None = None
    education: str | None = None
    school: str | None = None
    current_salary: float | None = None
    expected_salary: float | None = None
    status: str = "active"
    source_channel: str | None = None
    owner_id: int | None = None
    owner_name: str | None = None
    purchased_by_client_id: int | None = Field(None, description="NULL=自有渠道全客户可见")
    purchased_by_client_name: str | None = None
    summary: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    tags: list[CandidateTagOut] = Field(default_factory=list, description="详情接口填充")
    tag_map: dict[str, list[str]] = Field(default_factory=dict, description="按 tag_key 分组（服务层填充）")
    resume_file_count: int = 0
    application_count: int = 0


class CandidateApplicationBrief(BaseModel):
    id: int
    job_id: int
    job_title: str = ""
    client_id: int | None = None
    stage: str = "screening"
    status: str = "active"
    match_score: float | None = None
    created_at: datetime | None = None


class CandidateDetail(CandidateOut):
    resume_files: list[ResumeFileOut] = Field(default_factory=list)
    applications: list[CandidateApplicationBrief] = Field(default_factory=list)
    view_count: int = 0


class CandidateListQuery(PageParams):
    """候选人列表查询

    isolation_client_id 非空时强制简历隔离过滤（商业底线，不可绕过）。
    """

    isolation_client_id: int | None = Field(None, ge=1, description="代表哪个客户在看；空=内部视角")
    status: CandidateStatus | None = None
    city: str | None = Field(None, max_length=64)
    education: str | None = Field(None, max_length=32)
    educations: list[str] | None = None
    min_years: int | None = Field(None, ge=0, le=60)
    max_years: int | None = Field(None, ge=0, le=60)
    salary_min: float | None = Field(None, ge=0)
    salary_max: float | None = Field(None, ge=0)
    source_channel: str | None = Field(None, max_length=64)
    current_company: str | None = Field(None, max_length=128)
    tag_key: str | None = Field(None, max_length=64)
    tag_value: str | None = Field(None, max_length=256)
    skills: list[str] | None = Field(None, description="必须命中的技能标签（AND）")
    owner_id: int | None = None
    only_mine: bool = False
    has_resume: bool | None = None
    exclude_purchased: bool = Field(False, description="True=只看自有渠道（purchased_by_client_id IS NULL）")


class AutoTagRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    candidate_id: int = Field(..., ge=1)
    use_ai: bool = True
    overwrite: bool = Field(False, description="True=清掉旧的 AI 标签重打（人确认过的不动）")
    resume_file_id: int | None = Field(None, ge=1, description="指定用哪份简历正文，空=最新一份")


class AutoTagResult(BaseModel):
    candidate_id: int
    generated_by: str = "rule"
    created: int = 0
    updated: int = 0
    skipped: int = 0
    tags: list[CandidateTagOut] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ResumeViewCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    candidate_id: int = Field(..., ge=1)
    job_id: int | None = Field(None, ge=1)
    purpose: Literal["search", "recommend", "review", "detail"] = "detail"


class ResumeViewOut(ORMModel):
    id: int
    candidate_id: int
    viewer_id: int
    job_id: int | None = None
    purpose: str | None = None
    created_at: datetime | None = None


class CandidateStats(BaseModel):
    """人才库仪表盘"""

    total: int = 0
    visible_total: int = Field(0, description="当前隔离视角下可见数量")
    by_status: dict[str, int] = Field(default_factory=dict)
    by_education: dict[str, int] = Field(default_factory=dict)
    by_city: dict[str, int] = Field(default_factory=dict)
    by_source_channel: dict[str, int] = Field(default_factory=dict)
    owned: int = Field(0, description="自有渠道（purchased_by_client_id IS NULL）")
    purchased: int = Field(0, description="客户购买")
    parsed: int = 0
    pending_parse: int = 0
    vectorized: int = 0
    top_tags: list[dict[str, Any]] = Field(default_factory=list)
    isolation_client_id: int | None = None
