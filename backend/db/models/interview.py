"""面试·Offer"""
from sqlalchemy import String, Integer, Boolean, ForeignKey, Text, JSON, Float, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.db.models.base import Base, TimestampMixin


class Interview(Base, TimestampMixin):
    __tablename__ = "interview"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("application.id", ondelete="CASCADE"), nullable=False, index=True)
    round_num: Mapped[int] = mapped_column(Integer, default=1)
    interviewer_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    interviewer_title: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scheduled_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    location: Mapped[str | None] = mapped_column(String(256), nullable=True)
    meeting_link: Mapped[str | None] = mapped_column(String(512), nullable=True)

    status: Mapped[str] = mapped_column(String(32), default="scheduled")
    # scheduled / completed / cancelled / no_show / passed / failed

    # 面试反馈（结构化）
    feedback: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # {overall: "pass/fail", scores: {tech: 4, communication: 3}, strengths: [], concerns: [], notes: ""}
    feedback_raw: Mapped[str | None] = mapped_column(Text, nullable=True)

    application: Mapped["Application"] = relationship(back_populates="interviews")


class Offer(Base, TimestampMixin):
    __tablename__ = "offer"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("application.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)

    salary_base: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bonus: Mapped[float | None] = mapped_column(Float, nullable=True)
    equity: Mapped[str | None] = mapped_column(String(256), nullable=True)
    benefits: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_date: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)

    status: Mapped[str] = mapped_column(String(32), default="draft")
    # draft / sent / accepted / rejected / withdrawn / expired

    sent_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    responded_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    application: Mapped["Application"] = relationship(back_populates="offers")


from backend.db.models.application import Application  # noqa: E402
