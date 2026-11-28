from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app import planning
from app.main import create_app
from budgetcommon.events import TOPIC_TRANSACTIONS, InMemoryBus, new_event
from budgetcommon.security import create_token

MONTH = "2026-11"


class FakeTx:
    def __init__(self):
        self.calls = []

    async def recurring(self, token):
        self.calls.append(("recurring", token))
        return [{"kind": "expense", "amount": "1200.00", "category": "housing", "description": "rent",
                 "recurrence": "monthly", "next_due": date.today().isoformat()}]

    async def history(self, token, months, end_month):
        self.calls.append(("history", months, end_month))
        return [{"month": "x", "by_category": [{"category": "food_home", "kind": "expense", "total": "300"}]}]

    async def aclose(self):
        pass


@pytest.fixture
def bus():
    return InMemoryBus()


@pytest.fixture
def fake_tx():
    return FakeTx()


@pytest.fixture
def client(bus, fake_tx):
    with TestClient(create_app("sqlite://", bus, fake_tx)) as c:
        yield c


def auth(user_id=1):
    return {"Authorization": f"Bearer {create_token(user_id, 'u@t.io', 'user')}"}


def emit(bus, type_, user_id=1, before=None, after=None, event_id=None):
    event = new_event(type_, user_id=user_id, before=before, after=after)
    if event_id:
        event["event_id"] = event_id
    bus.publish(TOPIC_TRANSACTIONS, event)
    return event


def tx(amount, category="food_away", kind="expense", month=MONTH, id_=1):
    return {"id": id_, "kind": kind, "amount": amount, "category": category, "month": month}


def test_requires_auth(client):
    assert client.get("/budgets/status").status_code == 401


def test_status_from_events(client, bus):
    client.put(f"/budgets/{MONTH}", json={"limits": {"food_away": "200", "entertainment": "100"}}, headers=auth())
    emit(bus, "created", after=tx("3000", "salary", "income"))
    emit(bus, "created", after=tx("150"))
    emit(bus, "created", after=tx("60", "apparel"))

    s = client.get(f"/budgets/status?month={MONTH}", headers=auth()).json()
    rows = {r["category"]: r for r in s["categories"]}
    assert rows["food_away"]["spent"] == "150.00" and rows["food_away"]["remaining"] == "50.00"
    assert rows["food_away"]["status"] == "ok"
    assert rows["apparel"]["status"] == "unbudgeted"
    assert s["income"] == "3000.00" and s["expenses"] == "210.00" and s["surplus"] == "2790.00"
    assert s["unallocated"] == "2700.00"


def test_update_and_delete_events_adjust_totals(client, bus):
    emit(bus, "created", after=tx("100"))
    emit(bus, "updated", before=tx("100"), after=tx("40", "entertainment", month="2026-12"))
    s = client.get(f"/budgets/status?month={MONTH}", headers=auth()).json()
    assert {r["category"]: r["spent"] for r in s["categories"]} == {"food_away": "0.00"}
    emit(bus, "deleted", before=tx("40", "entertainment", month="2026-12"))
    s = client.get("/budgets/status?month=2026-12", headers=auth()).json()
    assert s["expenses"] == "0.00"


def test_duplicate_event_is_ignored(client, bus):
    emit(bus, "created", after=tx("100"), event_id="same")
    emit(bus, "created", after=tx("100"), event_id="same")
    assert client.get(f"/budgets/status?month={MONTH}", headers=auth()).json()["expenses"] == "100.00"


def test_users_isolated(client, bus):
    emit(bus, "created", user_id=2, after=tx("100"))
    assert client.get(f"/budgets/status?month={MONTH}", headers=auth(1)).json()["expenses"] == "0.00"


def test_limits_validation(client):
    assert client.put(f"/budgets/{MONTH}", json={"limits": {"bogus": "1"}}, headers=auth()).status_code == 422
    assert client.put(f"/budgets/{MONTH}", json={"limits": {"food_away": "-1"}}, headers=auth()).status_code == 422
    assert client.put("/budgets/2026-13", json={"limits": {}}, headers=auth()).status_code == 422
    assert client.get(f"/budgets/{MONTH}", headers=auth()).json()["limits"] == {}


def test_propose_and_apply_rebalance(client, bus):
    client.put(f"/budgets/{MONTH}", json={"limits": {
        "housing": "1500", "transportation": "200", "food_away": "300", "entertainment": "200"}}, headers=auth())
    emit(bus, "created", after=tx("2200", "salary", "income"))  # exactly covers budgets -> no unallocated
    emit(bus, "created", after=tx("100", "food_away"))           # 200 left in food_away, 200 in entertainment

    plan = client.post("/budgets/rebalance/propose",
                       json={"month": MONTH, "category": "transportation", "amount": "600"},
                       headers=auth()).json()
    deltas = {c["category"]: Decimal(c["delta"]) for c in plan["changes"]}
    assert deltas["transportation"] == Decimal("600")
    assert deltas["food_away"] == Decimal("-200") and deltas["entertainment"] == Decimal("-200")
    assert "housing" not in deltas  # essentials are never cut
    assert plan["covered"] == "400.00" and plan["uncovered"] == "200.00"

    # Proposing changes nothing
    assert client.get(f"/budgets/{MONTH}", headers=auth()).json()["limits"]["food_away"] == "300.00"

    changes = [{"category": c["category"], "new_limit": c["new_limit"]} for c in plan["changes"]]
    r = client.post("/budgets/rebalance/apply", json={"month": MONTH, "changes": changes, "reason": "car repair"},
                    headers=auth())
    assert r.status_code == 200
    limits = client.get(f"/budgets/{MONTH}", headers=auth()).json()["limits"]
    assert limits["transportation"] == "800.00" and limits["food_away"] == "100.00"
    hist = client.get("/budgets/rebalance/history", headers=auth()).json()
    assert hist[0]["reason"] == "car repair"


def test_projection_uses_tx_service_with_forwarded_token(client, fake_tx):
    headers = auth()  # mint once: tokens minted a second apart differ (iat/exp)
    r = client.get("/budgets/projection?days=30", headers=headers)
    assert r.status_code == 200
    p = r.json()
    assert Decimal(p["expenses_by_category"]["housing"]) == Decimal("1200.00")
    assert Decimal(p["variable_estimate_by_category"]["food_home"]) == pytest.approx(Decimal("295.69"), abs=1)
    assert fake_tx.calls[0][1] == headers["Authorization"][7:]


def test_unallocated_income_used_first():
    status = planning.budget_status({"food_away": Decimal("100")},
                                    [("salary", "income", Decimal("1000"))])
    plan = planning.propose_rebalance(status, "healthcare", Decimal("250"))
    assert plan["covered"] == "250.00" and plan["uncovered"] == "0.00"
    assert [c["category"] for c in plan["changes"]] == ["healthcare"]


def test_projection_does_not_double_count_recurring_items():
    """Rent entered by hand every month AND recorded as a recurring template must be counted once."""
    today = date(2026, 11, 1)
    rec = [{"kind": "expense", "amount": "1250", "category": "housing", "recurrence": "monthly",
            "next_due": "2026-11-01"},
           {"kind": "income", "amount": "2000", "category": "salary", "recurrence": "monthly",
            "next_due": "2026-11-15"}]
    month = {"by_category": [
        {"category": "housing", "kind": "expense", "total": "1250"},
        {"category": "salary", "kind": "income", "total": "2000"},
        {"category": "food_home", "kind": "expense", "total": "400"}]}
    p = planning.project(rec, [month, month, month], 30, today)
    assert Decimal(p["expenses_by_category"]["housing"]) == Decimal("1250.00")
    assert "housing" not in p["variable_estimate_by_category"]
    assert Decimal(p["expected_income"]) == Decimal("2000.00")
    assert Decimal(p["variable_estimate_by_category"]["food_home"]) == pytest.approx(Decimal("394.25"), abs=1)


def test_projection_weekly_occurrences():
    today = date(2026, 11, 1)
    rec = [{"kind": "income", "amount": "500", "category": "salary", "recurrence": "weekly",
            "next_due": "2026-11-02"}]
    p = planning.project(rec, [], 14, today)
    assert [u["date"] for u in p["upcoming_recurring"]] == ["2026-11-02", "2026-11-09"]
    assert p["expected_income"] == "1000.00"
