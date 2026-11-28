from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import JSON, DateTime, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


class BudgetLimit(Base):
    """User-set spending limit for one category in one month."""
    __tablename__ = "budget_limits"

    user_id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), primary_key=True)  # YYYY-MM
    category: Mapped[str] = mapped_column(String(30), primary_key=True)
    limit_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class MonthTotal(Base):
    """Read model built from Kafka `transactions` events (CQRS): running totals per
    user/month/category, so budget status never has to call the transactions service."""
    __tablename__ = "month_totals"

    user_id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    category: Mapped[str] = mapped_column(String(30), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))


class ProcessedEvent(Base):
    """Event ids already applied, making the consumer idempotent under redelivery."""
    __tablename__ = "processed_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RebalanceLog(Base):
    __tablename__ = "rebalance_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(index=True)
    month: Mapped[str] = mapped_column(String(7))
    changes: Mapped[list] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
