"""审计·限流·记忆原子"""
from sqlalchemy import String, Integer, Boolean, ForeignKey, Text, JSON, Float, DateTime
from sqlalchemy.orm import Mapped, mapped_column
from backend.db.models.base import Base, TimestampMixin, utcnow


class AuditLog(Base, TimestampMixin):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)  # create / update / delete / login / export
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)  # client / job / candidate / ...
    resource_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 变更前后对比
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(16), default="human")  # human / ai


class RateLimit(Base):
    __tablename__ = "rate_limit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)  # user_id:action 或 ip:action
    count: Mapped[int] = mapped_column(Integer, default=0)
    window_start: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False)
    window_seconds: Mapped[int] = mapped_column(Integer, default=60)
    limit: Mapped[int] = mapped_column(Integer, default=100)


class MemoryAtom(Base, TimestampMixin):
    """记忆原子 —— 数据飞轮的最小单元
    每次 AI 动作 / 人工决策 / 底座状态变更都写一条。
    五个数据底座视图 = 按 entity 聚合的查询。
    """
    __tablename__ = "memory_atom"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # 实体定位
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # client / job / candidate / application / channel / salary / system
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    # 内容
    atom_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # action / decision / insight / correction / event / observation
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # 四级标签
    tag_level: Mapped[str] = mapped_column(String(16), default="event")
    # long_term（画像级）/ event（事件级有保质期）/ insight（推断级人确认过）/ correction（人修正AI）

    # 来源
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # ai / human / system
    source_actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 关联
    related_application_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    related_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    related_client_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    # 保质期（event 级记忆过期后降权）
    expires_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # 人是否确认过

    # 向量（用于语义检索记忆）
    embedding_status: Mapped[str] = mapped_column(String(16), default="pending")
