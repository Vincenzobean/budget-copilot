import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from budgetcommon.events import InMemoryBus


@pytest.fixture
def bus():
    return InMemoryBus()


@pytest.fixture
def client(bus, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "admin@test.io")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-password")
    with TestClient(create_app("sqlite://", bus)) as c:
        yield c


def register(client, email="ana@test.io", password="hunter22!", **profile):
    return client.post("/auth/register", json={"email": email, "password": password, **profile})


def test_register_login_me(client):
    r = register(client, age_bracket="25_34", region="midwest", occupation="service")
    assert r.status_code == 201
    assert r.json()["user"]["role"] == "user"

    r = client.post("/auth/login", json={"email": "ANA@test.io", "password": "hunter22!"})
    assert r.status_code == 200
    token = r.json()["access_token"]

    r = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert r.json()["region"] == "midwest"


def test_duplicate_email_rejected(client):
    assert register(client).status_code == 201
    assert register(client).status_code == 409


def test_bad_credentials(client):
    register(client)
    assert client.post("/auth/login", json={"email": "ana@test.io", "password": "wrong-pass"}).status_code == 401
    assert client.post("/auth/login", json={"email": "nobody@test.io", "password": "whatever1"}).status_code == 401


def test_validation(client):
    assert register(client, password="short").status_code == 422
    assert register(client, region="mars").status_code == 422


def test_me_requires_token(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_update_profile(client):
    token = register(client).json()["access_token"]
    r = client.patch("/auth/me", json={"age_bracket": "35_44"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["age_bracket"] == "35_44"


def test_admin_seeded_and_admin_only_endpoint(client):
    user_token = register(client).json()["access_token"]
    assert client.get("/auth/users/count", headers={"Authorization": f"Bearer {user_token}"}).status_code == 403

    admin = client.post("/auth/login", json={"email": "admin@test.io", "password": "admin-password"}).json()
    assert admin["user"]["role"] == "admin"
    r = client.get("/auth/users/count", headers={"Authorization": f"Bearer {admin['access_token']}"})
    assert r.status_code == 200 and r.json()["users"] == 2


def test_usage_events_recorded(client, bus):
    register(client)
    client.get("/auth/me")
    routes = [(e["route"], e["status"]) for topic, e in bus.published if topic == "usage-events"]
    assert ("/auth/register", 201) in routes
    assert ("/auth/me", 401) in routes
