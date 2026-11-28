from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import add_months, next_occurrence
from budgetcommon.events import InMemoryBus
from budgetcommon.security import create_token


@pytest.fixture
def bus():
    return InMemoryBus()


@pytest.fixture
def client(bus):
    with TestClient(create_app("sqlite://", bus)) as c:
        yield c


def auth(user_id=1):
    return {"Authorization": f"Bearer {create_token(user_id, f'u{user_id}@t.io', 'user')}"}


def tx(**overrides):
    body = {"kind": "expense", "amount": "42.50", "category": "food_home",
            "description": "groceries", "occurred_on": "2026-11-03"}
    return {**body, **overrides}


def tx_events(bus):
    return [e for topic, e in bus.published if topic == "transactions"]


def test_requires_auth(client):
    assert client.get("/tx").status_code == 401
    assert client.post("/tx", json=tx()).status_code == 401


def test_crud_and_events(client, bus):
    r = client.post("/tx", json=tx(), headers=auth())
    assert r.status_code == 201
    tx_id = r.json()["id"]

    r = client.patch(f"/tx/{tx_id}", json={"amount": "50.00"}, headers=auth())
    assert r.status_code == 200 and r.json()["amount"] == "50.00"

    assert client.delete(f"/tx/{tx_id}", headers=auth()).status_code == 204
    assert client.get(f"/tx/{tx_id}", headers=auth()).status_code == 404

    events = tx_events(bus)
    assert [e["type"] for e in events] == ["created", "updated", "deleted"]
    assert events[1]["before"]["amount"] == "42.50" and events[1]["after"]["amount"] == "50.00"
    assert events[2]["after"] is None and events[2]["user_id"] == 1


def test_users_are_isolated(client):
    tx_id = client.post("/tx", json=tx(), headers=auth(1)).json()["id"]
    assert client.get(f"/tx/{tx_id}", headers=auth(2)).status_code == 404
    assert client.delete(f"/tx/{tx_id}", headers=auth(2)).status_code == 404
    assert client.get("/tx", headers=auth(2)).json()["total"] == 0


def test_category_must_match_kind(client):
    assert client.post("/tx", json=tx(kind="income", category="food_home"), headers=auth()).status_code == 422
    assert client.post("/tx", json=tx(amount="-5"), headers=auth()).status_code == 422
    tx_id = client.post("/tx", json=tx(), headers=auth()).json()["id"]
    assert client.patch(f"/tx/{tx_id}", json={"kind": "income"}, headers=auth()).status_code == 422


def test_list_filters_and_summary(client):
    client.post("/tx", json=tx(kind="income", category="salary", amount="3000"), headers=auth())
    client.post("/tx", json=tx(amount="100"), headers=auth())
    client.post("/tx", json=tx(amount="25", category="food_away"), headers=auth())
    client.post("/tx", json=tx(amount="999", occurred_on="2026-10-15"), headers=auth())

    page = client.get("/tx?month=2026-11&kind=expense", headers=auth()).json()
    assert page["total"] == 2

    s = client.get("/tx/summary?month=2026-11", headers=auth()).json()
    assert s["income"] == "3000.00" and s["expenses"] == "125.00" and s["net"] == "2875.00"

    hist = client.get("/tx/history?months=2&end_month=2026-11", headers=auth()).json()
    assert [h["month"] for h in hist] == ["2026-10", "2026-11"]
    assert hist[0]["expenses"] == "999.00"


def test_recurring_next_due(client):
    client.post("/tx", json=tx(category="housing", amount="1200", occurred_on="2020-01-31",
                               recurrence="monthly"), headers=auth())
    items = client.get("/tx/recurring", headers=auth()).json()
    assert len(items) == 1 and date.fromisoformat(items[0]["next_due"]) >= date.today()


def test_csv_import(client, bus):
    csv_body = (
        "date,kind,amount,category,description\n"
        "2026-11-01,expense,$1,200.00,housing,rent\n"  # comma inside unquoted amount -> bad row
        '2026-11-01,expense,"$1,200.00",housing,rent\n'
        "2026-11-02,income,2500,salary,paycheck\n"
        "not-a-date,expense,5,other,x\n"
    )
    r = client.post("/tx/import", files={"file": ("t.csv", csv_body, "text/csv")}, headers=auth())
    body = r.json()
    assert r.status_code == 200
    assert body["imported"] == 2
    assert len(body["errors"]) == 2
    assert len(tx_events(bus)) == 2


@pytest.mark.parametrize("start,recurrence,today,expected", [
    (date(2026, 1, 31), "monthly", date(2026, 2, 15), date(2026, 2, 28)),
    (date(2026, 1, 31), "monthly", date(2026, 3, 1), date(2026, 3, 31)),  # no drift after Feb
    (date(2026, 1, 1), "weekly", date(2026, 1, 9), date(2026, 1, 15)),
    (date(2024, 2, 29), "yearly", date(2025, 1, 1), date(2025, 2, 28)),
    (date(2026, 5, 1), "monthly", date(2026, 1, 1), date(2026, 5, 1)),  # future start
    (date(2026, 5, 1), "none", date(2026, 1, 1), None),
])
def test_next_occurrence(start, recurrence, today, expected):
    assert next_occurrence(start, recurrence, today) == expected


def test_add_months_wraps_year():
    assert add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert add_months(date(2026, 1, 15), -2) == date(2025, 11, 15)
