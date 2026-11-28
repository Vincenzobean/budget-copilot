from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Benchmark(Base):
    """Latest annual mean spending for one peer group and category (BLS CE)."""
    __tablename__ = "benchmarks"

    dimension: Mapped[str] = mapped_column(String(20), primary_key=True)  # all|age|region|occupation
    group: Mapped[str] = mapped_column(String(40), primary_key=True)
    category: Mapped[str] = mapped_column(String(30), primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    annual_mean: Mapped[float] = mapped_column(Float)
    series_id: Mapped[str] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(20), default="bls_api")  # bls_api | seed
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
