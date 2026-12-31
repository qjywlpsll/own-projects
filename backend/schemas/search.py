"""匹配搜索 Schema（底座④）

⚠ SQL 层面强制简历隔离（purchased_by_client_id），向量层面 expr="array_contains(...)"。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams
from backend.schemas.candidate import CandidateTagOut

SearchMode = Literal["vector", "keyword", "tag", "hybrid"]
SearchScope = Literal["candidates", "jobs", "both"]


class SearchRequest(BaseModel):
    """统一搜索入口"""

    model_config = ConfigDict(extra="ignore")

    q: str = Field("", max_length=1000, description="搜索词（向量/关键词共用）")
    mode: SearchMode = Field("hybrid", description="检索模式")
    scope: SearchScope = Field("candidates", description="搜索范围")
    top_k: int = Field(20, ge=1, le=200)

    # 简历隔离（商业底线，不可绕过）
    isolation_client_id: int | None = Field(None, ge=1)

    # 多维精确过滤
    job_id: int | None = Field(None, ge=1, description="关联岗位（搜人时限定）")
    client_id: int | None = Field(None, ge=1, description="客户维度过滤")
    city: str | None = Field(None, max_length=64)
    cities: list[str] | None = Field(None)
    education: str | None = Field(None, max_length=32)
    educations: list[str] | None = Field(None)
    min_years: int | None = Field(None, ge=0, le=60)
    max_years: int | None = Field(None, ge=0, le=60)
    current_company: str | None = Field(None, max_length=128)
    current_title: str | None = Field(None, max_length=128)
    skills: list[str] | None = Field(None, description="必须命中的技能标签（AND）")
    industries: list[str] | None = Field(None)
    salary_min: float | None = Field(None, ge=0)
    salary_max: float | None = Field(None, ge=0)
    source_channel: str | None = Field(None, max_length=64)
    status: str | None = Field(None, max_length=32, description="候选人状态 active/placed/blacklist")

    # 岗位筛选（scope=jobs时）
    job_status: str | None = Field(None, max_length=32)
    department: str | None = Field(None, max_length=128)

    # 混合权重（仅 mode=hybrid）
    vector_weight: float = Field(0.5, ge=0.0, le=1.0, description="向量检索权重")
    keyword_weight: float = Field(0.3, ge=0.0, le=1.0, description="关键词检索权重")
    tag_weight: float = Field(0.2, ge=0.0, le=1.0, description="标签检索权重")

    # 只出结果不解释
    brief_only: bool = Field(False, description="True=不生成摘要理由，省 token")

    # 预取建议
    min_score: float | None = Field(None, ge=0.0, le=100.0, description="最低匹配分数")
    sort_by: str | None = Field(None, description="score / years / salary / updated，默认 score")


class CandidateHit(BaseModel):
    """候选人搜索命中项"""

    candidate_id: int
    score: float = 0.0
    vector_score: float | None = None
    keyword_score: float | None = None
    tag_score: float | None = None
    rank: int = 0

    # 候选人摘要
    name: str = ""
    city: str | None = None
    current_title: str | None = None
    current_company: str | None = None
    years_experience: int | None = None
    education: str | None = None
    expected_salary: float | None = None
    status: str = "active"

    # 隔离判定
    visible: bool = Field(True, description="当前隔离视角下是否可见")
    visible_reason: str = Field("", description="不可见原因：owned/purchased_by_X/blocked")

    # 标签
    top_tags: list[CandidateTagOut] = Field(default_factory=list)
    skill_tags: list[str] = Field(default_factory=list)

    # 匹配理由
    match_points: list[str] = Field(default_factory=list, description="匹配点列表")
    risk_points: list[str] = Field(default_factory=list, description="风险点列表")
    match_summary: str = Field("", description="匹配摘要（AI 生成）")

    # 关联
    matched_resume_file_id: int | None = None
    matched_chunks: list[str] = Field(default_factory=list, description="命中的向量库 text 片段")
    application_id: int | None = Field(None, description="如已有推荐流程则返回")
    application_stage: str | None = None

    resume_file_count: int = 0
    has_resume: bool = False
    purchased_by_client_id: int | None = None
    source_channel: str | None = None


class JobHit(BaseModel):
    """岗位搜索命中项"""

    job_id: int
    score: float = 0.0
    rank: int = 0
    title: str = ""
    client_name: str = ""
    client_id: int = 0
    department: str | None = None
    city: str | None = None
    status: str = "open"
    salary_min: float | None = None
    salary_max: float | None = None
    headcount: int = 1
    summary: str = ""
    hard_requirements: list[str] = Field(default_factory=list)
    match_points: list[str] = Field(default_factory=list)
    matched_chunks: list[str] = Field(default_factory=list)
    application_count: int = 0
    hired_count: int = 0


class SearchResult(BaseModel):
    """搜索结果"""

    query: str = ""
    mode: str = "hybrid"
    total: int = 0
    candidate_hits: list[CandidateHit] = Field(default_factory=list)
    job_hits: list[JobHit] = Field(default_factory=list)
    facets: dict[str, Any] = Field(default_factory=dict, description="facets 聚合，如按城市/学历/技能")
    suggestions: list[str] = Field(default_factory=list, description="搜索建议（拼写纠错/扩展关键词）")
    isolation_client_id: int | None = None
    generated_by: str = "rule"
    time_ms: int | None = None


class MatchExplainRequest(BaseModel):
    """为单个候选人×岗位生成匹配解释"""

    model_config = ConfigDict(extra="ignore")

    candidate_id: int = Field(..., ge=1)
    job_id: int = Field(..., ge=1)
    use_ai: bool = Field(True, description="False=只用评分公式不调用 LLM")
    token_budget: int = Field(6000, ge=1000, le=20000)


class ScoreBreakdown(BaseModel):
    """匹配分拆解"""

    vector_score: float | None = None
    keyword_score: float | None = None
    tag_score: float | None = None
    hard_check: int = Field(0, description="硬性要求通过数/总数")
    hard_fails: list[str] = Field(default_factory=list, description="未通过的硬性要求")
    soft_check: int = 0
    overall: float = 0.0
    reason_short: str = "<5 words"


class MatchExplainResult(BaseModel):
    candidate_id: int
    job_id: int
    score: float = 0.0
    score_breakdown: ScoreBreakdown | None = None
    match_points: list[str] = Field(default_factory=list)
    risk_points: list[str] = Field(default_factory=list)
    summary: str = ""
    hard_requirements_met: bool = True
    is_recommend: bool = Field(False, description="是否建议推荐（分数阈值+硬性通过）")
    matched_tags: list[str] = Field(default_factory=list)
    missing_tags: list[str] = Field(default_factory=list)
    generated_by: str = "rule"
    token_usage: dict[str, int] = Field(default_factory=dict)


class FacetRequest(BaseModel):
    """聚合查询"""

    model_config = ConfigDict(extra="ignore")

    facet_fields: list[str] = Field(default_factory=list, max_length=10, description="city/education/skills/source_channel")
    top_n: int = Field(5, ge=1, le=50)
    filter_query: SearchRequest | None = None


class FacetResult(BaseModel):
    facets: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    total: int = 0


class SearchHistoryItem(BaseModel):
    query: str
    mode: str = "hybrid"
    total: int = 0
    searched_at: datetime | None = None


class QuickSearchRequest(BaseModel):
    """快捷搜索（工作台/看板内快速搜索候选人姓名/电话/公司）"""

    model_config = ConfigDict(extra="ignore")

    q: str = Field(..., min_length=1, max_length=200)
    top_k: int = Field(10, ge=1, le=50)
    isolation_client_id: int | None = Field(None, ge=1)