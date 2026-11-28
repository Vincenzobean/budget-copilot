import calendar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import Date, DateTime, Index, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def add_months(d: date, months: int) -> date:
    """Same day-of-month N months later, clamped to month end (Jan 31 + 1 -> Feb 28/29)."""
    month_index = d.month - 1 + months
    year, month = d.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def next_occurrence(start: date, recurrence: str, today: date) -> date | None:
    """First occurrence of a recurring item on or after `today`."""
    if recurrence == "none":
        return None
    if start >= today:
        return start
    if recurrence == "weekly":
        weeks = -(-(today - start).days // 7)  # ceil
        return start + timedelta(weeks=weeks)
    step = 12 if recurrence == "yearly" else 1
    n = 0
    candidate = start
    while candidate < today:
        n += step
        candidate = add_months(start, n)  # always from start, so day-of-month never drifts
    return candidate


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (Index("ix_tx_user_date", "user_id", "occurred_on"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(10))  # income | expense
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    category: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(String(200), default="")
    occurred_on: Mapped[date] = mapped_column(Date)
    recurrence: Mapped[str] = mapped_column(String(10), default="none")  # none|weekly|monthly|yearly
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    def to_event(self) -> dict:
        """Compact representation carried in Kafka events."""
        return {
            "id": self.id,
            "kind": self.kind,
            "amount": str(self.amount),
            "category": self.category,
            "month": self.occurred_on.strftime("%Y-%m"),
        }
