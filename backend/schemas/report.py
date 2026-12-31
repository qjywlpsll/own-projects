"""复盘报告 Schema（底座⑨）"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.schemas.common import ORMModel, PageParams

ReportType = Literal["delivery", "internal_review", "client_summary", "periodic"]
ReportFormat = Literal["json", "markdown", "html"]


class ReportGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    report_type: ReportType = "delivery"
    format: ReportFormat = "json"

    # 范围
    job_id: int | None = Field(None, ge=1, description="岗位维度")
    client_id: int | None = Field(None, ge=1, description="客户维度")
    application_ids: list[int] | None = Field(None, description="限定某些推荐")
    date_from: datetime | None = None
    date_to: datetime | None = None

    # 选项
    use_ai: bool = Field(True, description="是否调用 AI 生成叙述段")
    persist: bool = Field(True, description="是否落库 memory_atom 飞轮")
    write_memory: bool = True
    include_vectors: bool = Field(False, description="是否包含向量检索的历史相似案例")
    token_budget: int = Field(20000, ge=4000, le=50000)


class ReportJobSection(BaseModel):
    """岗位维度数据"""

    job_id: int
    title: str = ""
    client_id: int | None = None
    client_name: str = ""
    status: str = ""
    salary_range: str = ""
    headcount: int = 0
    hired: int = 0
    total_applications: int = 0
    funnel: dict[str, int] = Field(default_factory=dict, description="各 stage 数量")
    avg_time_to_hire: float | None = Field(None, description="平均录用天数")
    conversion_rate: float | None = Field(None, description="转化率(%)")
    top_sources: list[dict[str, Any]] = Field(default_factory=list)
    top_skills: list[dict[str, Any]] = Field(default_factory=list)
    salary_closing: dict[str, Any] | None = None
    recommendations: list[str] = Field(default_factory=list)


class ReportClientSection(BaseModel):
    """客户维度数据"""

    client_id: int
    name: str = ""
    industry: str | None = None
    cooperation_start: str = ""
    total_jobs: int = 0
    total_hired: int = 0
    active_jobs: int = 0
    total_revenue: float | None = None
    avg_time_to_hire: float | None = None
    conversion_rate: float | None = None
    funnel_aggregate: dict[str, int] = Field(default_factory=dict)
    salary_bands: list[dict[str, Any]] = Field(default_factory=list)
    satisfaction: str | None = None
    risks: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


class ReportChannelSection(BaseModel):
    """渠道效果"""

    by_source: list[dict[str, Any]] = Field(default_factory=list)
    best_channels: list[str] = Field(default_factory=list)
    worst_channels: list[str] = Field(default_factory=list)
    cost_per_hire: dict[str, Any] = Field(default_factory=dict)


class ReportSummary(BaseModel):
    overview: str = Field("", description="总览叙事段")
    key_metrics: dict[str, Any] = Field(default_factory=dict)
    highlights: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    action_items: list[str] = Field(default_factory=list)


class Report(BaseModel):
    """报告主体"""

    report_type: str = "delivery"
    title: str = ""
    generated_at: datetime | None = None
    date_range: dict[str, Any] | None = None

    summary: ReportSummary = Field(default_factory=ReportSummary)
    job_sections: list[ReportJobSection] = Field(default_factory=list)
    client_section: ReportClientSection | None = None
    channel_section: ReportChannelSection | None = None

    # 相似案例（向量检索）
    similar_cases: list[dict[str, Any]] = Field(default_factory=list)
    # 内部复盘特定字段
    lessons_learned: list[str] = Field(default_factory=list)
    process_efficiency: dict[str, Any] | None = None
    # AI 建议
    ai_recommendations: list[str] = Field(default_factory=list)
    generated_by: str = "rule"
    token_usage: dict[str, int] = Field(default_factory=dict)

    # 关联记忆
    related_memory_atoms: list[dict[str, Any]] = Field(default_factory=list)


class ReportOut(BaseModel):
    """API 返回的报告"""

    id: str = Field("", description="临时 id，不落 Report 表")
    report_type: str = "delivery"
    title: str = ""
    format: str = "json"
    content: Report = Field(default_factory=Report)
    markdown: str | None = Field(None, description="format=markdown 时填充")
    html: str | None = Field(None, description="format=html 时填充")
    generated_at: datetime | None = None
    generated_by: str = "rule"


class ReportListQuery(PageParams):
    report_type: ReportType | None = None
    job_id: int | None = None
    client_id: int | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None


class DashboardSnapshot(BaseModel):
    """工作台仪表盘数据"""

    active_applications: int = 0
    active_jobs: int = 0
    active_clients: int = 0
    today_actions: int = 0
    need_attention: int = 0
    funnel_overall: dict[str, int] = Field(default_factory=dict)
    this_month_hired: int = 0
    this_month_revenue: float | None = None
    warranty_risks: int = 0
    overdue_actions: int = 0
    todos: list[dict[str, Any]] = Field(default_factory=list)
    # 数据飞轮仪表盘
    memory_stats: dict[str, Any] | None = None
    channel_stats: list[dict[str, Any]] | None = None
    # 主控AI早报（预留字段）
    master_brief: str | None = None
    master_brief_generated_at: datetime | None = None


class DataFlywheelView(BaseModel):
    """数据飞轮五大视图"""

    client_profiles: list[dict[str, Any]] = Field(default_factory=list, description="客户画像视图")
    job_profiles: list[dict[str, Any]] = Field(default_factory=list, description="岗位画像视图")
    candidate_tags: list[dict[str, Any]] = Field(default_factory=list, description="候选人标签视图")
    channel_effectiveness: list[dict[str, Any]] = Field(default_factory=list, description="渠道效果视图")
    salary_bands: list[dict[str, Any]] = Field(default_factory=list, description="薪资成交区间视图")
    generated_at: datetime | None = None