"""客户·联系人"""
from sqlalchemy import String, Integer, Boolean, ForeignKey, Text, JSON, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.db.models.base import Base, TimestampMixin, SoftDeleteMixin


class Client(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "client"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    industry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scale: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 人数规模
    city: Mapped[str | None] = mapped_column(String(64), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    website: Mapped[str | None] = mapped_column(String(256), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 合作状态
    status: Mapped[str] = mapped_column(String(32), default="active")  # active / paused / closed
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"), nullable=True)  # 归属顾问

    # 画像（AI 生成 + 人确认）
    profile_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    profile_tags: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    contacts: Mapped[list["ClientContact"]] = relationship(back_populates="client", cascade="all, delete-orphan")
    jobs: Mapped[list["Job"]] = relationship(back_populates="client")


class ClientContact(Base, TimestampMixin):
    __tablename__ = "client_contact"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("client.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(64), nullable=True)  # 职位
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email: Mapped[str | None] = mapped_column(String(128), nullable=True)
    wechat: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    client: Mapped["Client"] = relationship(back_populates="contacts")


# 避免循环导入
from backend.db.models.job import Job  # noqa: E402
