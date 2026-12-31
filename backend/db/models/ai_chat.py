"""AI 主控台：会话 / 消息 / 每日首次早报记录"""
from sqlalchemy import String, Integer, Text, JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.models.base import Base, TimestampMixin


class AiConversation(Base, TimestampMixin):
    __tablename__ = "ai_conversation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(128), default="新对话")


class AiMessage(Base, TimestampMixin):
    __tablename__ = "ai_message"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("ai_conversation.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user / assistant
    content: Mapped[str] = mapped_column(Text, default="")
    actions: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 本轮执行的底座任务（给 UI 展示卡片）


class AiDailyBrief(Base, TimestampMixin):
    __tablename__ = "ai_daily_brief"
    __table_args__ = (UniqueConstraint("user_id", "brief_date", name="uq_ai_daily_brief_user_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    brief_date: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-DD（本地日期）
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str] = mapped_column(Text, default="")
