import asyncio
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from budgetcommon.db import get_session
from budgetcommon.security import CurrentUser, require_admin, require_user

from . import bls, loader
from .clients import UpstreamClient
from .compare import build_comparison
from .models import Benchmark

router = APIRouter(prefix="/benchmark", tags=["benchmark"])


def load_peers(db: Session) -> tuple[dict[tuple[str, str], dict[str, float]], int | None]:
    peers: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    year = None
    for row in db.scalars(select(Benchmark)):
        peers[(row.dimension, row.group)][row.category] = row.annual_mean
        year = max(year or 0, row.year)
    return peers, year


def get_upstream(request: Request) -> UpstreamClient:
    return request.app.state.upstream


@router.get("/groups", summary="Peer groups available for comparison (public)")
def groups() -> dict:
    return {dim: {g: label for g, (_code, label) in gs.items()} for dim, (_demo, gs) in bls.DIMENSIONS.items()}


@router.get("/peers", summary="Average monthly spending for a peer group (public BLS data, no login needed)")
def peers(dimension: str = Query("all", pattern="^(all|age|region|occupation)$"), group: str = "all",
          db: Session = Depends(get_session)) -> dict:
    rows = db.scalars(select(Benchmark).where(Benchmark.dimension == dimension, Benchmark.group == group)).all()
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown peer group")
    return {
        "dimension": dimension,
        "group": group,
        "label": bls.group_label(dimension, group),
        "year": rows[0].year,
        "source": rows[0].source,
        "avg_household_size": next((r.annual_mean for r in rows if r.category == bls.PERSONS), None),
        "monthly": {r.category: round(r.annual_mean / 12, 2) for r in rows if r.category != bls.PERSONS},
    }


@router.get("/compare", summary="Compare your spending with households like yours")
async def compare(months: int = Query(3, ge=1, le=12), user: CurrentUser = Depends(require_user),
                  upstream: UpstreamClient = Depends(get_upstream),
                  db: Session = Depends(get_session)) -> dict:
    # Completed months only; the current month would understate spending.
    end_month = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    profile, history = await asyncio.gather(
        upstream.profile(user.token), upstream.history(user.token, months, end_month)
    )
    peer_data, year = load_peers(db)
    return build_comparison(profile, history, peer_data, year)


@router.get("/status", summary="Where the benchmark data came from")
def data_status(db: Session = Depends(get_session)) -> dict:
    row = db.scalars(select(Benchmark).limit(1)).first()
    return {
        "rows": db.scalar(select(func.count()).select_from(Benchmark)),
        "source": row.source if row else None,
        "year": row.year if row else None,
        "loaded_at": row.loaded_at.isoformat() if row else None,
    }


@router.post("/refresh", summary="Re-download BLS data (admin only; BLS limits daily requests)")
async def refresh(request: Request, _: CurrentUser = Depends(require_admin)) -> dict:
    return await asyncio.to_thread(loader.refresh, request.app.state.db.SessionLocal, request.app.state.fetcher)
