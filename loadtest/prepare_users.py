"""Pre-register a pool of load-test users and save their tokens, so the measured app
workload isn't dominated by bcrypt password hashing during sign-up.

    python loadtest/prepare_users.py --host http://localhost:8080 --count 200

Writes loadtest/results/users.json: [{"email", "password", "token"}]. Tokens last an hour
(JWT_TTL_SECONDS); re-run this before a long test session.
"""
import argparse
import json
import random
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent / "results" / "users.json"
PASSWORD = "load-test-password"
MONTH = date.today().strftime("%Y-%m")
EXPENSES = ["food_home", "food_away", "transportation", "entertainment", "apparel", "utilities"]


def make_user(host: str) -> dict:
    with httpx.Client(base_url=host, timeout=120) as c:
        email = f"load-{uuid.uuid4().hex[:12]}@example.com"
        r = c.post("/auth/register", json={
            "email": email, "password": PASSWORD, "household_size": random.randint(1, 4),
            "age_bracket": random.choice(["25_34", "35_44"]), "region": random.choice(["midwest", "south"])})
        r.raise_for_status()
        token = r.json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}
        c.post("/tx", headers=h, json={"kind": "income", "amount": "4000", "category": "salary",
                                       "occurred_on": f"{MONTH}-01", "description": "Paycheck",
                                       "recurrence": "monthly"}).raise_for_status()
        c.put(f"/budgets/{MONTH}", headers=h, json={"limits": {e: 300 for e in EXPENSES}}).raise_for_status()
        return {"email": email, "password": PASSWORD, "token": token}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", required=True)
    p.add_argument("--count", type=int, default=200)
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()
    with ThreadPoolExecutor(args.workers) as pool:
        users = list(pool.map(lambda _: make_user(args.host), range(args.count)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(users))
    print(f"wrote {len(users)} users to {OUT}")


if __name__ == "__main__":
    main()
