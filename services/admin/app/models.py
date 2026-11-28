from sqlalchemy import JSON, Float, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class UsageBucket(Base):
    """Per-minute, per-endpoint aggregate. Storing a latency histogram instead of raw
    events keeps the table small under load and lets us estimate percentiles."""
    __tablename__ = "usage_buckets"

    minute: Mapped[str] = mapped_column(String(16), primary_key=True)  # 'YYYY-MM-DDTHH:MM' UTC
    service: Mapped[str] = mapped_column(String(40), primary_key=True)
    method: Mapped[str] = mapped_column(String(10), primary_key=True)
    route: Mapped[str] = mapped_column(String(200), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    client_errors: Mapped[int] = mapped_column(Integer, default=0)  # 4xx
    server_errors: Mapped[int] = mapped_column(Integer, default=0)  # 5xx
    total_ms: Mapped[float] = mapped_column(Float, default=0.0)
    max_ms: Mapped[float] = mapped_column(Float, default=0.0)
    hist: Mapped[list] = mapped_column(JSON)
