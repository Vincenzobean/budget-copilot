import pytest
from fastapi.testclient import TestClient

from app import bls
from app.compare import build_comparison, user_monthly_average
from app.main import create_app
from budgetcommon.events import InMemoryBus
from budgetcommon.security import create_token


class FakeUpstream:
    def __init__(self, profile=None, history=None):
        self._profile = profile or {"age_bracket": "25_34", "region": "midwest", "occupation": None}
        self._history = history or [
            {"month": "2026-09", "by_category": [{"category": "food_away", "kind": "expense", "total": "600"},
                                                 {"category": "salary", "kind": "income", "total": "4000"}]},
            {"month": "2026-10", "by_category": [{"category": "food_away", "kind": "expense", "total": "600"}]},
        ]

    async def profile(self, token):
        return self._profile

    async def history(self, token, months, end_month):
        return self._history

    async def aclose(self):
        pass


def failing_fetcher():
    raise RuntimeError("network down")


@pytest.fixture
def client():
    app = create_app("sqlite://", InMemoryBus(), FakeUpstream(), fetcher=failing_fetcher)
    with TestClient(app) as c:
        yield c


USER = {"Authorization": f"Bearer {create_token(1, 'u@t.io', 'user')}"}
ADMIN = {"Authorization": f"Bearer {create_token(9, 'a@t.io', 'admin')}"}


def test_falls_back_to_seed_when_api_fails(client):
    s = client.get("/benchmark/status").json()
    assert s["source"] == "seed" and s["rows"] == len(bls.all_series())


def test_public_peer_data(client):
    r = client.get("/benchmark/peers?dimension=age&group=25_34")
    assert r.status_code == 200
    body = r.json()
    assert body["label"] == "Age 25-34"
    assert body["monthly"]["total"] > 1000
    assert client.get("/benchmark/peers?dimension=age&group=martian").status_code == 404


def test_compare_requires_login(client):
    assert client.get("/benchmark/compare").status_code == 401


def test_compare(client):
    body = client.get("/benchmark/compare", headers=USER).json()
    assert set(body["groups"]) == {"all", "age", "region"}
    assert body["missing_profile_fields"] == ["occupation", "household_size"]
    assert body["household_size"] == 1 and body["household_size_assumed"] is True
    food_away = next(c for c in body["categories"] if c["category"] == "food_away")
    assert food_away["you"] == 600.0
    assert food_away["age"] > 0 and food_away["region"] > 0
    assert any(i["category"] == "food_away" and i["pct_diff"] > 0 for i in body["insights"])


def test_refresh_is_admin_only(client):
    assert client.post("/benchmark/refresh", headers=USER).status_code == 403
    assert client.post("/benchmark/refresh", headers=ADMIN).json()["source"] == "seed"


def test_uses_api_rows_when_fetch_succeeds():
    rows = bls.read_seed()
    app = create_app("sqlite://", InMemoryBus(), FakeUpstream(), fetcher=lambda: rows)
    with TestClient(app) as c:
        assert c.get("/benchmark/status").json()["source"] == "bls_api"


def test_all_series_ids_are_well_formed():
    ids = [s.series_id for s in bls.all_series()]
    assert len(ids) == len(set(ids)) == 18 * (len(bls.ITEMS) + 1)  # + household size per group
    assert "CXUFOODAWAYLB0403M" in ids and "CXUTOTALEXPLB0101M" in ids and "CXU980010LB0101M" in ids


def test_peer_spending_scaled_to_household_size():
    peers = {("all", "all"): {"food_home": 4800.0, bls.PERSONS: 4.0}}
    history = [{"by_category": [{"category": "food_home", "kind": "expense", "total": "200"}]}]
    single = build_comparison({}, history, peers, 2025)
    row = next(c for c in single["categories"] if c["category"] == "food_home")
    assert row["all"] == 200.0  # $400/mo for 4 people * sqrt(1/4)
    four = build_comparison({"household_size": 4}, history, peers, 2025)
    assert next(c for c in four["categories"] if c["category"] == "food_home")["all"] == 400.0


def test_one_insight_per_category_using_strongest_group():
    peers = {("all", "all"): {}, ("age", "25_34"): {"food_away": 2400.0, bls.PERSONS: 1.0},
             ("region", "west"): {"food_away": 3600.0, bls.PERSONS: 1.0}}
    history = [{"by_category": [{"category": "food_away", "kind": "expense", "total": "600"}]}]
    out = build_comparison({"age_bracket": "25_34", "region": "west", "household_size": 1}, history, peers, 2025)
    assert len(out["insights"]) == 1
    assert out["insights"][0]["dimension"] == "age" and out["insights"][0]["pct_diff"] == 200.0


def test_user_average_includes_empty_months():
    avg = user_monthly_average([
        {"by_category": [{"category": "apparel", "kind": "expense", "total": "90"}]},
        {"by_category": []},
        {"by_category": []},
    ])
    assert avg == {"apparel": 30.0, "total": 30.0}


def test_no_insight_for_tiny_or_zero_categories():
    peers = {("all", "all"): {"food_away": 1200.0}, ("age", "25_34"): {"food_away": 1200.0, "education": 120.0}}
    out = build_comparison({"age_bracket": "25_34"},
                           [{"by_category": [{"category": "education", "kind": "expense", "total": "500"}]}],
                           peers, 2025)
    # education peer is $10/mo (< $25 floor), food_away user spend is 0 -> no insights
    assert out["insights"] == []
