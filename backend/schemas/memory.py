"""记忆存取 Schema（底座⑩）

记忆原子 = 数据飞轮最小单元。
五个数据底座视图 = 按 entity 聚合的查询结果（不是独立存储）。
四级标签：correction > long_term > insight > event
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

EntityType = Literal[
    "client", "job", "candidate", "application",
    "channel", "salary", "system",
]
AtomType = Literal[
    "action", "decision", "insight", "correction",
    "event", "observation", "profile", "fact", "preference",
]
TagLevel = Literal["correction", "long_term", "insight", "event"]
AtomSource = Literal["ai", "human", "system"]


class MemoryAtomCreate(BaseModel):
    """写入记忆原子"""

    model_config = ConfigDict(extra="ignore")

    entity_type: EntityType
    entity_id: int | None = Field(None, ge=1)
    atom_type: AtomType
    content: str = Field(..., min_length=1, max_length=8000)
    structured_data: dict[str, Any] | None = None
    tag_level: TagLevel | None = Field(None, description="空=自动判定")
    source: AtomSource = "system"
    source_actor_id: int | None = Field(None, ge=1)
    related_application_id: int | None = Field(None, ge=1)
    related_job_id: int | None = Field(None, ge=1)
    related_client_id: int | None = Field(None, ge=1)
    expires_at: datetime | None = Field(None, description="空=event 级默认 +90d")
    is_confirmed: bool | None = Field(None, description="空=自动判定")

    @field_validator("content")
    @classmethod
    def _strip_content(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("记忆内容不能为空")
        return v


class MemoryAtomUpdate(BaseModel):
    """更新记忆（只允许改 content/tag_level/is_confirmed/expires_at）"""

    model_config = ConfigDict(extra="ignore")

    content: str | None = Field(None, max_length=8000)
    tag_level: TagLevel | None = None
    is_confirmed: bool | None = None
    expires_at: datetime | None = None
    structured_data: dict[str, Any] | None = None
    reason: str | None = Field(None, max_length=500)


class MemoryAtomOut(ORMModel):
    id: int
    entity_type: str
    entity_id: int | None = None
    entity_name: str | None = Field(None, description="服务层填充，如客户端名称/岗位名")
    atom_type: str = "event"
    content: str = ""
    structured_data: dict[str, Any] | None = None
    tag_level: str = "event"
    source: str = "system"
    source_actor_id: int | None = None
    source_actor_name: str | None = None
    related_application_id: int | None = None
    related_job_id: int | None = None
    related_client_id: int | None = None
    expires_at: datetime | None = None
    is_confirmed: bool = False
    embedding_status: str = "pending"
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # 透视信息
    age_days: int | None = None
    is_expired: bool = False


class MemoryQuery(BaseModel):
    """记忆检索"""

    model_config = ConfigDict(extra="ignore")

    entity_type: EntityType | None = None
    entity_id: int | None = None
    entity_ids: list[int] | None = Field(None, max_length=200)
    tag_levels: list[TagLevel] | None = Field(None, description="空=全部，按优先级排序返回")
    atom_types: list[AtomType] | None = None
    source: AtomSource | None = None
    related_application_id: int | None = None
    related_job_id: int | None = None
    related_client_id: int | None = None
    keyword: str | None = Field(None, max_length=256)
    min_confirmed: bool | None = Field(None, description="None=不限 True=只看已确认 False=只看未确认")
    include_expired: bool = False
    order: Literal["priority", "newest", "relevance"] = "priority"
    limit: int = Field(20, ge=1, le=200)


class MemoryContextQuery(BaseModel):
    """AI 任务上下文组装查询"""

    model_config = ConfigDict(extra="ignore")

    task_type: str = Field("", max_length=64, description="jd_parse / match_scoring / salary_advice / ...")
    entity_ids: dict[str, list[int]] = Field(
        default_factory=dict,
        description="{'client': [1,2], 'job': [3], 'candidate': [4]} 要拉取上下文的实体 ID",
    )
    token_budget: int = Field(8000, ge=1000, le=40000, description="返回内容的 token 预算上限")
    top_n_per_entity: int = Field(5, ge=1, le=20)
    min_tag_level: str | None = Field(None, description="最低标签级别，如 'event'")
    exclude_expired: bool = True


class MemoryContextResult(BaseModel):
    """上下文组装结果"""

    task_type: str = ""
    total_tokens: int = 0
    budget_used_pct: float = 0.0
    atoms: list[MemoryAtomOut] = Field(default_factory=list)
    aggregated: dict[str, Any] = Field(default_factory=dict, description="按 entity_type 聚合摘要")
    summary: str = ""
    generated_at: datetime | None = None


class MemoryView(BaseModel):
    """一个数据飞轮视图"""

    view_name: str = ""
    entity_type: str = ""
    entity_id: int | None = None
    entity_name: str | None = None
    summary: str = ""
    atoms: list[MemoryAtomOut] = Field(default_factory=list)
    aggregated: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list, description="画像标签（如有）")
    generated_at: datetime | None = None


class MemoryViewResult(BaseModel):
    """五个视图聚合"""

    client_profiles: list[MemoryView] = Field(default_factory=list)
    job_profiles: list[MemoryView] = Field(default_factory=list)
    candidate_tags_view: list[MemoryView] = Field(default_factory=list)
    channel_effectiveness: list[dict[str, Any]] = Field(default_factory=list)
    salary_bands: list[dict[str, Any]] = Field(default_factory=list)
    generated_at: datetime | None = None


class MemoryStats(BaseModel):
    """记忆系统统计"""

    total: int = 0
    by_entity_type: dict[str, int] = Field(default_factory=dict)
    by_tag_level: dict[str, int] = Field(default_factory=dict)
    by_atom_type: dict[str, int] = Field(default_factory=dict)
    by_source: dict[str, int] = Field(default_factory=dict)
    unconfirmed_insights: int = 0
    expired: int = 0
    pending_embedding: int = 0
    old_events: int = Field(0, description="超过90天未清理的 event 级")
    write_rate_24h: int = Field(0, description="最近 24h 写入量（估计）")


class MemoryPurgeRequest(BaseModel):
    """清理请求"""

    model_config = ConfigDict(extra="ignore")

    older_than_days: int = Field(365, ge=30)
    tag_levels: list[TagLevel] | None = Field(None, description="只清理指定级别，空=event")
    dry_run: bool = True
    max_rows: int = Field(10000, ge=1, le=100000)


class MemoryPurgeResult(BaseModel):
    deleted: int = 0
    kept: int = 0
    dry_run: bool = True


class MemoryListQuery(PageParams):
    entity_type: EntityType | None = None
    entity_id: int | None = None
    tag_level: TagLevel | None = None
    atom_type: AtomType | None = None
    source: AtomSource | None = None
    keyword: str | None = Field(None, max_length=256)
    date_from: datetime | None = None
    date_to: datetime | None = None
    is_confirmed: bool | None = None
    include_expired: bool = False