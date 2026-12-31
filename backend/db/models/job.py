"""岗位·岗位要求"""
from sqlalchemy import String, Integer, Boolean, ForeignKey, Text, JSON, Float, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.db.models.base import Base, TimestampMixin, SoftDeleteMixin


class Job(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("client.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    department: Mapped[str | None] = mapped_column(String(128), nullable=True)
    city: Mapped[str | None] = mapped_column(String(64), nullable=True)
    headcount: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="open")  # open / paused / filled / closed

    # 薪资
    salary_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_months: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 几薪

    # JD 原文
    jd_raw: Mapped[str | None] = mapped_column(Text, nullable=True)

    # AI 拆解后的结构化画像
    profile: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # profile 结构: {hard_requirements: [], soft_requirements: [], risk_points: [], summary: ""}

    owner_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"), nullable=True)

    client: Mapped["Client"] = relationship(back_populates="jobs")
    requirements: Mapped[list["JobRequirement"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    applications: Mapped[list["Application"]] = relationship(back_populates="job")


class JobRequirement(Base, TimestampMixin):
    __tablename__ = "job_requirement"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)  # hard / soft / risk
    content: Mapped[str] = mapped_column(Text, nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0)  # 权重
    is_must: Mapped[bool] = mapped_column(Boolean, default=False)  # 是否一票否决

    job: Mapped["Job"] = relationship(back_populates="requirements")


from backend.db.models.client import Client  # noqa: E402
from backend.db.models.application import Application  # noqa: E402
