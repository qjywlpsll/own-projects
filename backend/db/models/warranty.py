"""质保跟踪"""
from sqlalchemy import String, Integer, Boolean, ForeignKey, Text, JSON, Float, DateTime, Date
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.db.models.base import Base, TimestampMixin


class Warranty(Base, TimestampMixin):
    __tablename__ = "warranty"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("application.id", ondelete="CASCADE"), nullable=False, index=True, unique=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("client.id"), nullable=False)

    warranty_days: Mapped[int] = mapped_column(Integer, default=90)
    start_date: Mapped[object | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[object | None] = mapped_column(Date, nullable=True)

    status: Mapped[str] = mapped_column(String(32), default="active")
    # active / completed / breached / cancelled

    # 回访节点
    checkpoints: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # [{day: 7, status: "done", result: "适应良好"}, {day: 30, ...}, {day: 60, ...}, {day: 90, ...}]

    # 离职预警
    risk_level: Mapped[str] = mapped_column(String(16), default="low")  # low / medium / high
    risk_signals: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # 尾款
    final_payment_status: Mapped[str] = mapped_column(String(32), default="pending")
    final_payment_amount: Mapped[float | None] = mapped_column(Float, nullable=True)

    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    application: Mapped["Application"] = relationship()


from backend.db.models.application import Application  # noqa: E402
