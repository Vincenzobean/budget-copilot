import pytest
from fastapi.testclient import TestClient

from app.aggregator import Agg, percentile
from app.main import create_app
from budgetcommon.events import TOPIC_USAGE, InMemoryBus, new_event
from budgetcommon.security import create_token


@pytest.fixture
def bus():
    return InMemoryBus()


@pytest.fixture
def client(bus):
    with TestClient(create_app("sqlite://", bus, background_flush=False)) as c:
        yield c


ADMIN = {"Authorization": f"Bearer {create_token(99, 'admin@t.io', 'admin')}"}
USER = {"Authorization": f"Bearer {create_token(1, 'u@t.io', 'user')}"}


def usage(bus, service="transactions", route="/tx", status=200, latency=12.0, method="GET"):
    bus.publish(TOPIC_USAGE, new_event("request", service=service, method=method, route=route,
                                       status=status, latency_ms=latency, user_id=1))


def test_access_control(client):
    assert client.get("/admin/stats").status_code == 401
    assert client.get("/admin/stats", headers=USER).status_code == 403
    assert client.get("/admin/stats", headers=ADMIN).status_code == 200


def test_stats_per_endpoint(client, bus):
    for latency in [5, 8, 12, 15, 40, 90, 150]:
        usage(bus, latency=latency)
    usage(bus, status=404, latency=3)
    usage(bus, status=500, latency=900)
    usage(bus, service="budget", route="/budgets/status", latency=20)

    body = client.get("/admin/stats?minutes=5", headers=ADMIN).json()
    eps = {(e["service"], e["route"]): e for e in body["endpoints"]}
    tx = eps[("transactions", "/tx")]
    assert tx["count"] == 9
    assert tx["client_errors"] == 1 and tx["server_errors"] == 1
    assert tx["error_rate"] == pytest.approx(2 / 9, abs=1e-3)
    assert tx["max_ms"] == 900
    assert 10 <= tx["p50_ms"] <= 20
    assert tx["p95_ms"] > 100
    assert eps[("budget", "/budgets/status")]["count"] == 1
    # The admin's own request is tracked too, by the same middleware.
    assert body["totals"]["count"] >= 10


def test_filter_by_service_and_rollup(client, bus):
    usage(bus, service="auth", route="/auth/login", method="POST")
    usage(bus, service="budget", route="/budgets/status")
    body = client.get("/admin/stats?service=auth", headers=ADMIN).json()
    assert {e["service"] for e in body["endpoints"]} == {"auth"}
    services = {s["service"] for s in client.get("/admin/stats/services", headers=ADMIN).json()}
    assert {"auth", "budget"} <= services


def test_flush_merges_into_existing_bucket(client, bus):
    usage(bus)
    client.get("/admin/stats", headers=ADMIN)  # flushes first event
    usage(bus)
    series = client.get("/admin/stats/timeseries?service=transactions", headers=ADMIN).json()
    assert sum(p["count"] for p in series) == 2


def test_percentile_estimates():
    agg = Agg()
    for ms in range(1, 101):  # 1..100 ms uniformly
        agg.add(200, ms)
    assert 40 <= percentile(agg.hist, 0.5, agg.max_ms) <= 60
    assert 90 <= percentile(agg.hist, 0.95, agg.max_ms) <= 100
    assert percentile([0] * 14, 0.5, 0) == 0.0
