"""质保管理 Schema（底座⑧）"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.common import ORMModel, PageParams

WarrantyStatus = Literal["active", "completed", "breached", "cancelled", "extended"]
RiskLevel = Literal["low", "medium", "high", "critical"]
CheckpointStatus = Literal["pending", "done", "skipped", "overdue"]
PaymentStatus = Literal["pending", "partial", "paid", "overdue", "waived", "disputed"]


class WarrantyCheckpoint(BaseModel):
    """回访节点（7/30/60/90 天）"""

    model_config = ConfigDict(extra="ignore")

    label: str = Field("", description="如 '7天首访'")
    day: int = Field(..., ge=1, le=365, description="入职后第几天")
    status: CheckpointStatus = "pending"
    scheduled_date: date | None = None
    completed_at: datetime | None = None
    result: str | None = Field(None, max_length=2000, description="回访结果摘要")
    notes: str | None = Field(None, max_length=2000)

    @field_validator("day")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("节点天数必须 >= 1")
        return v


class WarrantyCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    application_id: int = Field(..., ge=1)
    client_id: int = Field(..., ge=1)
    warranty_days: int = Field(90, ge=7, le=365, description="质保天数，默认 90")
    start_date: date | None = Field(None, description="入职日期，空=今天")
    custom_checkpoints: list[int] | None = Field(None, description="自定义回访节点天数，空=默认[7,30,60,90]")
    final_payment_amount: float | None = Field(None, ge=0, description="尾款金额")
    notes: str | None = Field(None, max_length=4000)
    # 副作用
    advance_application: bool = Field(True, description="自动把流程推进 warranty")
    write_memory: bool = True


class WarrantyUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    warranty_days: int | None = Field(None, ge=7, le=365)
    start_date: date | None = None
    end_date: date | None = None
    status: WarrantyStatus | None = None
    risk_level: RiskLevel | None = None
    risk_signals: dict[str, Any] | None = Field(None, description="离职风险信号")
    final_payment_status: PaymentStatus | None = None
    final_payment_amount: float | None = Field(None, ge=0)
    notes: str | None = Field(None, max_length=4000)
    reason: str | None = Field(None, max_length=500)


class CheckpointUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    warranty_id: int = Field(..., ge=1)
    day: int = Field(..., ge=1, le=365)
    status: CheckpointStatus
    result: str | None = Field(None, max_length=2000)
    notes: str | None = Field(None, max_length=2000)
    update_risk: bool = Field(True, description="是否据此更新整体风险等级")
    write_memory: bool = True


class RiskSignalInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    signals: dict[str, Any] = Field(..., description="风险信号 JSON")
    reason: str | None = Field(None, max_length=2000)


class WarrantyOut(ORMModel):
    id: int
    application_id: int
    client_id: int
    warranty_days: int = 90
    start_date: date | None = None
    end_date: date | None = None
    status: str = "active"
    checkpoints: list[WarrantyCheckpoint] = Field(default_factory=list)
    risk_level: str = "low"
    risk_signals: dict[str, Any] | None = None
    final_payment_status: str = "pending"
    final_payment_amount: float | None = None
    days_remaining: int | None = Field(None, description="距 end_date 剩余天数，负=已过期")
    days_since_start: int | None = None
    overdue_checkpoints: list[WarrantyCheckpoint] = Field(default_factory=list)
    notes: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # 服务层填充
    application_stage: str | None = None
    candidate_id: int | None = None
    candidate_name: str | None = None
    job_id: int | None = None
    job_title: str | None = None
    client_name: str | None = None


class WarrantyDetail(WarrantyOut):
    events: list[dict[str, Any]] = Field(default_factory=list)


class WarrantyListQuery(PageParams):
    application_id: int | None = None
    candidate_id: int | None = None
    client_id: int | None = None
    status: WarrantyStatus | None = None
    risk_level: RiskLevel | None = None
    final_payment_status: PaymentStatus | None = None
    days_remaining_max: int | None = Field(None, ge=0, description="质保剩余天数上限（筛即将到期）")
    overdue_only: bool = Field(False, description="只看有逾期回访节点的")
    isolation_client_id: int | None = Field(None, ge=1)


class WarrantyReminder(BaseModel):
    """质保提醒"""

    warranty_id: int
    application_id: int
    candidate_name: str = ""
    client_name: str = ""
    job_title: str = ""
    days_remaining: int | None = None
    status: str = "active"
    risk_level: str = "low"
    checkpoints: list[WarrantyCheckpoint] = Field(default_factory=list)
    overdue_checkpoints: list[WarrantyCheckpoint] = Field(default_factory=list)
    final_payment_status: str = "pending"
    final_payment_amount: float | None = None
    level: str = Field("normal", description="normal / warning / urgent")


class WarrantyStats(BaseModel):
    """质保仪表盘"""

    total: int = 0
    active: int = 0
    completed: int = 0
    breached: int = 0
    completed_rate: float = 0.0
    overdue_checkpoint_total: int = 0
    payment_pending: int = 0
    payment_paid: int = 0
    payment_amount_pending: float = 0.0
    payment_amount_collected: float = 0.0
    by_risk: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    top_risks: list[dict[str, Any]] = Field(default_factory=list)