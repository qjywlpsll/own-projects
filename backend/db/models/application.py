"""推荐流程·事件"""
from sqlalchemy import String, Integer, Boolean, ForeignKey, Text, JSON, Float, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.db.models.base import Base, TimestampMixin


class Application(Base, TimestampMixin):
    """一次推荐 = 一个候选人 × 一个岗位 的全流程"""
    __tablename__ = "application"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"), nullable=True)

    # 状态机（13 态）
    stage: Mapped[str] = mapped_column(String(32), default="screening", index=True)
    # screening → intent_confirmed → recommended → interview_scheduled →
    # interviewing → interview_passed → offer_pending → offer_sent →
    # offer_accepted → onboarding → warranty → completed / failed / withdrawn

    status: Mapped[str] = mapped_column(String(32), default="active")  # active / blocked / frozen / closed
    priority: Mapped[int] = mapped_column(Integer, default=0)  # 0=正常 1=紧急 2=客户催

    # 匹配信息
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    match_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_details: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # 薪资
    expected_salary: Mapped[float | None] = mapped_column(Float, nullable=True)
    offered_salary: Mapped[float | None] = mapped_column(Float, nullable=True)

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    candidate: Mapped["Candidate"] = relationship(back_populates="applications")
    job: Mapped["Job"] = relationship(back_populates="applications")
    events: Mapped[list["ApplicationEvent"]] = relationship(back_populates="application", cascade="all, delete-orphan")
    interviews: Mapped[list["Interview"]] = relationship(back_populates="application")
    offers: Mapped[list["Offer"]] = relationship(back_populates="application")


class ApplicationEvent(Base, TimestampMixin):
    """流程事件流水 —— 每次状态变更、AI 动作、人工决策都记一条"""
    __tablename__ = "application_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("application.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # stage_change / ai_action / human_decision / note / exception / retry
    from_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)  # human / ai_master / ai_executor / system
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_metadata: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    application: Mapped["Application"] = relationship(back_populates="events")


from backend.db.models.candidate import Candidate  # noqa: E402
from backend.db.models.job import Job  # noqa: E402
from backend.db.models.interview import Interview, Offer  # noqa: E402
