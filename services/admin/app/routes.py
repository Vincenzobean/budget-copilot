from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from budgetcommon.db import get_session
from budgetcommon.security import CurrentUser, require_admin

from .aggregator import Agg, merge, percentile
from .models import UsageBucket

# Every endpoint here requires the admin role (401 without a token, 403 for normal users).
router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _since(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")


def _summary(agg: Agg, minutes: int) -> dict:
    errors = agg.client_errors + agg.server_errors
    return {
        "count": agg.count,
        "client_errors": agg.client_errors,
        "server_errors": agg.server_errors,
        "error_rate": round(errors / agg.count, 4) if agg.count else 0.0,
        "avg_ms": round(agg.total_ms / agg.count, 2) if agg.count else 0.0,
        "p50_ms": percentile(agg.hist, 0.50, agg.max_ms),
        "p95_ms": percentile(agg.hist, 0.95, agg.max_ms),
        "p99_ms": percentile(agg.hist, 0.99, agg.max_ms),
        "max_ms": round(agg.max_ms, 2),
        "avg_rps": round(agg.count / (minutes * 60), 3),
    }


def _flush(request: Request) -> None:
    # Fold in anything received since the last background flush so results are current.
    request.app.state.aggregator.flush()


@router.get("/stats", summary="Usage statistics per service endpoint")
def stats(request: Request,
          minutes: int = Query(60, ge=1, le=60 * 24 * 30, description="Look-back window"),
          service: str | None = None,
          db: Session = Depends(get_session)) -> dict:
    _flush(request)
    q = select(UsageBucket).where(UsageBucket.minute >= _since(minutes))
    if service:
        q = q.where(UsageBucket.service == service)
    groups: dict[tuple, list[UsageBucket]] = defaultdict(list)
    all_rows = []
    for row in db.scalars(q):
        groups[(row.service, row.method, row.route)].append(row)
        all_rows.append(row)
    endpoints = [
        {"service": s, "method": m, "route": r, **_summary(merge(rows), minutes)}
        for (s, m, r), rows in groups.items()
    ]
    endpoints.sort(key=lambda e: e["count"], reverse=True)
    return {
        "window_minutes": minutes,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": _summary(merge(all_rows), minutes),
        "endpoints": endpoints,
    }


@router.get("/stats/services", summary="Per-service rollup")
def per_service(request: Request, minutes: int = Query(60, ge=1, le=60 * 24 * 30),
                db: Session = Depends(get_session)) -> list[dict]:
    _flush(request)
    groups: dict[str, list[UsageBucket]] = defaultdict(list)
    for row in db.scalars(select(UsageBucket).where(UsageBucket.minute >= _since(minutes))):
        groups[row.service].append(row)
    out = [{"service": s, **_summary(merge(rows), minutes)} for s, rows in groups.items()]
    return sorted(out, key=lambda e: e["count"], reverse=True)


@router.get("/stats/timeseries", summary="Per-minute request count and latency")
def timeseries(request: Request, minutes: int = Query(60, ge=1, le=60 * 24),
               service: str | None = None, route: str | None = None,
               db: Session = Depends(get_session)) -> list[dict]:
    _flush(request)
    q = select(UsageBucket).where(UsageBucket.minute >= _since(minutes))
    if service:
        q = q.where(UsageBucket.service == service)
    if route:
        q = q.where(UsageBucket.route == route)
    by_minute: dict[str, list[UsageBucket]] = defaultdict(list)
    for row in db.scalars(q):
        by_minute[row.minute].append(row)
    out = []
    for minute in sorted(by_minute):
        agg = merge(by_minute[minute])
        s = _summary(agg, 1)
        out.append({"minute": minute, "count": s["count"], "errors": agg.client_errors + agg.server_errors,
                    "avg_ms": s["avg_ms"], "p95_ms": s["p95_ms"]})
    return out


@router.get("/whoami", summary="Confirms the caller is an admin")
def whoami(user: CurrentUser = Depends(require_admin)) -> dict:
    return {"id": user.id, "email": user.email, "role": user.role}
