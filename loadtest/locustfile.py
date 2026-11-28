"""Locust workloads.

AppUser  - the steady-state mix signed-in users generate (dashboards, adding expenses,
           projections, peer comparison). Uses pre-registered users from prepare_users.py
           so the measurement isn't dominated by one-off sign-up cost.
AuthUser - repeated logins. bcrypt hashing is intentionally CPU-expensive, so this isolates
           the auth service's CPU bottleneck and exercises its autoscaler.

The AI chat endpoint is excluded: its latency is dominated by the LLM call itself.
"""
import itertools
import json
import random
from datetime import date
from pathlib import Path

from locust import HttpUser, between, task

MONTH = date.today().strftime("%Y-%m")
EXPENSES = ["food_home", "food_away", "transportation", "entertainment", "apparel", "utilities"]
USERS_FILE = Path(__file__).resolve().parent / "results" / "users.json"
_pool = itertools.cycle(json.loads(USERS_FILE.read_text())) if USERS_FILE.exists() else None


def _next_user() -> dict:
    if _pool is None:
        raise RuntimeError("Run loadtest/prepare_users.py first to create the user pool")
    return next(_pool)


class AppUser(HttpUser):
    wait_time = between(0.5, 1.5)  # think time between actions

    def on_start(self):
        self.client.headers["Authorization"] = f"Bearer {_next_user()['token']}"

    @task(5)
    def budget_status(self):
        self.client.get(f"/budgets/status?month={MONTH}", name="/budgets/status")

    @task(3)
    def list_transactions(self):
        self.client.get(f"/tx?month={MONTH}&limit=50", name="/tx [GET]")

    @task(3)
    def add_transaction(self):
        self.client.post("/tx", name="/tx [POST]", json={
            "kind": "expense", "amount": f"{random.uniform(5, 120):.2f}", "category": random.choice(EXPENSES),
            "occurred_on": date.today().isoformat(), "description": "load test"})

    @task(1)
    def projection(self):
        self.client.get("/budgets/projection?days=30", name="/budgets/projection")

    @task(1)
    def compare(self):
        self.client.get("/benchmark/compare", name="/benchmark/compare")

    @task(1)
    def profile(self):
        self.client.get("/auth/me", name="/auth/me")


class AuthUser(HttpUser):
    wait_time = between(1, 3)

    @task
    def login(self):
        u = _next_user()
        self.client.post("/auth/login", name="/auth/login", json={"email": u["email"], "password": u["password"]})
