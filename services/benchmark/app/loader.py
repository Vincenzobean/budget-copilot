"""Loads BLS benchmarks into the database: live API first, bundled CSV as fallback."""
import logging
from collections.abc import Callable

from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker

from budgetcommon.settings import env

from . import bls
from .models import Benchmark

log = logging.getLogger("benchmark.loader")


def store(session_factory: sessionmaker, rows: list[dict], source: str) -> int:
    with session_factory() as db:
        db.execute(delete(Benchmark))
        for row in rows:
            db.add(Benchmark(dimension=row["dimension"], group=row["group"], category=row["category"],
                             year=row["year"], annual_mean=row["annual_mean"],
                             series_id=row["series_id"], source=source))
        db.commit()
    return len(rows)


def refresh(session_factory: sessionmaker, fetcher: Callable[[], list[dict]] | None = None) -> dict:
    """Try the BLS API; fall back to the seed CSV if it fails or returns too little."""
    fetcher = fetcher or (lambda: bls.fetch(bls.all_series(), api_key=env("BLS_API_KEY")))
    expected = len(bls.all_series())
    try:
        rows = fetcher()
        if len(rows) < expected * 0.9:
            raise RuntimeError(f"BLS returned only {len(rows)}/{expected} series")
        return {"source": "bls_api", "rows": store(session_factory, rows, "bls_api")}
    except Exception as exc:
        log.warning("BLS API refresh failed (%s); loading bundled seed data", exc)
        return {"source": "seed", "rows": store(session_factory, bls.read_seed(), "seed"),
                "error": str(exc)}


def ensure_loaded(session_factory: sessionmaker, fetcher: Callable[[], list[dict]] | None = None) -> None:
    """On startup: only load if empty, to stay well within BLS's daily request quota."""
    with session_factory() as db:
        if db.scalar(select(func.count()).select_from(Benchmark)):
            return
    if env("BLS_OFFLINE", "false").lower() == "true":
        store(session_factory, bls.read_seed(), "seed")
    else:
        refresh(session_factory, fetcher)
