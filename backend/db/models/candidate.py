"""候选人·简历·标签·查看记录"""
from sqlalchemy import String, Integer, Boolean, ForeignKey, Text, JSON, Float, DateTime, Date
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.db.models.base import Base, TimestampMixin, SoftDeleteMixin


class Candidate(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "candidate"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    email: Mapped[str | None] = mapped_column(String(128), nullable=True)
    gender: Mapped[str | None] = mapped_column(String(8), nullable=True)
    birth_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    city: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # 职业信息
    current_company: Mapped[str | None] = mapped_column(String(128), nullable=True)
    current_title: Mapped[str | None] = mapped_column(String(128), nullable=True)
    years_experience: Mapped[int | None] = mapped_column(Integer, nullable=True)
    education: Mapped[str | None] = mapped_column(String(32), nullable=True)  # 学历
    school: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # 薪资
    current_salary: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_salary: Mapped[float | None] = mapped_column(Float, nullable=True)

    # 状态
    status: Mapped[str] = mapped_column(String(32), default="active")  # active / placed / blacklist
    source_channel: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 来源渠道

    # 归属
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"), nullable=True)
    purchased_by_client_id: Mapped[int | None] = mapped_column(
        ForeignKey("client.id"), nullable=True,
        comment="哪个客户购买了这份简历，NULL=自有渠道全客户可见"
    )

    # AI 生成的摘要
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    resume_files: Mapped[list["ResumeFile"]] = relationship(back_populates="candidate", cascade="all, delete-orphan")
    tags: Mapped[list["CandidateTag"]] = relationship(back_populates="candidate", cascade="all, delete-orphan")
    applications: Mapped[list["Application"]] = relationship(back_populates="candidate")


class ResumeFile(Base, TimestampMixin):
    __tablename__ = "resume_file"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate.id", ondelete="CASCADE"), nullable=False, index=True)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_name: Mapped[str] = mapped_column(String(256), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # SHA-256 去重
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    mime_type: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # 解析结果
    parsed_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_status: Mapped[str] = mapped_column(String(32), default="pending")  # pending / done / failed
    parsed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # 向量入库状态
    vector_status: Mapped[str] = mapped_column(String(32), default="pending")  # pending / done / failed

    # 购买方（简历隔离关键字段）
    purchased_by_client_id: Mapped[int | None] = mapped_column(
        ForeignKey("client.id"), nullable=True,
        comment="哪个客户购买，NULL=自有"
    )

    candidate: Mapped["Candidate"] = relationship(back_populates="resume_files")


class CandidateTag(Base, TimestampMixin):
    __tablename__ = "candidate_tag"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate.id", ondelete="CASCADE"), nullable=False, index=True)
    tag_key: Mapped[str] = mapped_column(String(64), nullable=False)  # skill / industry / stability / ...
    tag_value: Mapped[str] = mapped_column(String(256), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)  # AI 置信度
    source: Mapped[str] = mapped_column(String(32), default="ai")  # ai / human / system
    confirmed_by_human: Mapped[bool] = mapped_column(Boolean, default=False)

    candidate: Mapped["Candidate"] = relationship(back_populates="tags")


class ResumeView(Base, TimestampMixin):
    __tablename__ = "resume_view"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate.id", ondelete="CASCADE"), nullable=False, index=True)
    viewer_id: Mapped[int] = mapped_column(ForeignKey("user.id"), nullable=False)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("job.id"), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(64), nullable=True)  # search / recommend / review


from backend.db.models.application import Application  # noqa: E402
