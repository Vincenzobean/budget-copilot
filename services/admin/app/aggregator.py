"""In-memory aggregation of usage events, flushed to the database every few seconds.

Kafka can deliver hundreds of events per second during a load test; writing one row
per event would make the admin service the bottleneck. Instead events are folded into
per-minute buckets in memory and merged into the DB in one transaction per flush.
"""
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy.orm import sessionmaker

from .models import UsageBucket

# Upper bounds (ms) of latency histogram buckets; the last bucket is open-ended.
BOUNDS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]


def bucket_index(latency_ms: float) -> int:
    for i, bound in enumerate(BOUNDS):
        if latency_ms <= bound:
            return i
    return len(BOUNDS)


@dataclass
class Agg:
    count: int = 0
    client_errors: int = 0
    server_errors: int = 0
    total_ms: float = 0.0
    max_ms: float = 0.0
    hist: list[int] = field(default_factory=lambda: [0] * (len(BOUNDS) + 1))

    def add(self, status: int, latency_ms: float) -> None:
        self.count += 1
        self.client_errors += 400 <= status < 500
        self.server_errors += status >= 500
        self.total_ms += latency_ms
        self.max_ms = max(self.max_ms, latency_ms)
        self.hist[bucket_index(latency_ms)] += 1


def percentile(hist: list[int], p: float, max_ms: float) -> float:
    """Estimate the p-th percentile by linear interpolation inside the histogram bucket."""
    total = sum(hist)
    if total == 0:
        return 0.0
    target = p * total
    cumulative = 0
    for i, n in enumerate(hist):
        if n and cumulative + n >= target:
            lower = BOUNDS[i - 1] if i > 0 else 0.0
            upper = BOUNDS[i] if i < len(BOUNDS) else max(max_ms, lower)
            upper = min(upper, max_ms) if max_ms else upper
            return round(lower + (upper - lower) * (target - cumulative) / n, 2)
        cumulative += n
    return round(max_ms, 2)


Key = tuple[str, str, str, str]  # minute, service, method, route


class Aggregator:
    def __init__(self, session_factory: sessionmaker) -> None:
        self.session_factory = session_factory
        self._pending: dict[Key, Agg] = {}
        self._lock = threading.Lock()

    def record(self, event: dict) -> None:
        if event.get("type") != "request":
            return
        key = (event["ts"][:16], event["service"], event["method"], event["route"])
        with self._lock:
            self._pending.setdefault(key, Agg()).add(int(event["status"]), float(event["latency_ms"]))

    def flush(self) -> int:
        with self._lock:
            pending, self._pending = self._pending, {}
        if not pending:
            return 0
        with self.session_factory() as db:
            for key, agg in pending.items():
                row = db.get(UsageBucket, key)
                if row is None:
                    row = UsageBucket(minute=key[0], service=key[1], method=key[2], route=key[3],
                                      count=0, client_errors=0, server_errors=0, total_ms=0.0, max_ms=0.0,
                                      hist=[0] * (len(BOUNDS) + 1))
                    db.add(row)
                row.count += agg.count
                row.client_errors += agg.client_errors
                row.server_errors += agg.server_errors
                row.total_ms += agg.total_ms
                row.max_ms = max(row.max_ms, agg.max_ms)
                row.hist = [a + b for a, b in zip(row.hist, agg.hist)]  # reassign so JSON change is tracked
            db.commit()
        return len(pending)


def merge(rows: Iterable[UsageBucket]) -> Agg:
    total = Agg()
    for r in rows:
        total.count += r.count
        total.client_errors += r.client_errors
        total.server_errors += r.server_errors
        total.total_ms += r.total_ms
        total.max_ms = max(total.max_ms, r.max_ms)
        total.hist = [a + b for a, b in zip(total.hist, r.hist)]
    return total
