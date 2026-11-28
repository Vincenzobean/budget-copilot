"""End-to-end smoke test against a running deployment (docker compose or Kubernetes).

    python scripts/smoke_test.py --base http://localhost:8080
    python scripts/smoke_test.py --base https://<your-ec2-host> --admin-email ... --admin-password ...

Admin credentials default to ADMIN_EMAIL / ADMIN_PASSWORD from the environment or .env.
"""
import argparse
import os
import sys
import time
import uuid
from datetime import date
from pathlib import Path

import httpx


def load_dotenv() -> None:
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


class Check:
    failures = 0

    @classmethod
    def ok(cls, cond: bool, what: str, detail: object = "") -> None:
        print(f"  [{'PASS' if cond else 'FAIL'}] {what}" + (f"  ({detail})" if detail and not cond else ""))
        cls.failures += 0 if cond else 1


def main() -> int:
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://localhost:8080")
    p.add_argument("--admin-email", default=os.environ.get("ADMIN_EMAIL"))
    p.add_argument("--admin-password", default=os.environ.get("ADMIN_PASSWORD"))
    args = p.parse_args()
    c = httpx.Client(base_url=args.base, timeout=120)
    month = date.today().strftime("%Y-%m")

    print("1. health checks")
    for prefix in ["auth", "tx", "budgets", "benchmark", "assistant", "admin"]:
        r = c.get(f"/{prefix}/health")
        Check.ok(r.status_code == 200, f"/{prefix}/health", r.status_code)

    print("2. register + login")
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
    r = c.post("/auth/register", json={"email": email, "password": "smoke-test-pw",
                                       "age_bracket": "25_34", "region": "midwest",
                                       "occupation": "technical_sales_clerical"})
    Check.ok(r.status_code == 201, "register", r.text)
    r = c.post("/auth/login", json={"email": email, "password": "smoke-test-pw"})
    Check.ok(r.status_code == 200, "login", r.text)
    user = {"Authorization": f"Bearer {r.json()['access_token']}"}

    print("3. access control")
    Check.ok(c.get("/tx").status_code == 401, "GET /tx without token -> 401")
    Check.ok(c.get("/admin/stats").status_code == 401, "GET /admin/stats without token -> 401")
    Check.ok(c.get("/admin/stats", headers=user).status_code == 403, "GET /admin/stats as user -> 403")

    print("4. transactions + budgets (Kafka-fed status)")
    for body in [
        {"kind": "income", "amount": "3200", "category": "salary", "occurred_on": f"{month}-01", "description": "Paycheck"},
        {"kind": "expense", "amount": "1100", "category": "housing", "occurred_on": f"{month}-01",
         "description": "Rent", "recurrence": "monthly"},
        {"kind": "expense", "amount": "180", "category": "food_away", "occurred_on": f"{month}-02", "description": "Restaurants"},
    ]:
        r = c.post("/tx", json=body, headers=user)
        Check.ok(r.status_code == 201, f"POST /tx {body['description']}", r.text)
    r = c.put(f"/budgets/{month}", headers=user, json={"limits": {
        "housing": 1100, "food_away": 300, "entertainment": 200, "transportation": 150, "food_home": 400}})
    Check.ok(r.status_code == 200, "PUT budgets", r.text)

    status = None
    for _ in range(30):  # wait for the Kafka consumer in budget-svc
        status = c.get(f"/budgets/status?month={month}", headers=user).json()
        if status.get("expenses") == "1280.00":
            break
        time.sleep(1)
    Check.ok(status.get("expenses") == "1280.00", "budget status reflects transactions via Kafka", status)

    r = c.post("/budgets/rebalance/propose", headers=user,
               json={"month": month, "category": "transportation", "amount": 600})
    Check.ok(r.status_code == 200 and r.json()["changes"], "rebalance proposal", r.text)
    r = c.get("/budgets/projection?days=30", headers=user)
    Check.ok(r.status_code == 200, "projection", r.text)

    print("5. benchmark")
    r = c.get("/benchmark/compare", headers=user)
    Check.ok(r.status_code == 200 and r.json()["categories"], "peer comparison", r.text[:200])

    print("6. assistant")
    r = c.post("/assistant/chat", headers=user, json={"message": "My car repair cost $600 unexpectedly."})
    Check.ok(r.status_code == 200, "chat", r.text[:300])
    if r.status_code == 200:
        body = r.json()
        print(f"     mode={body['mode']} tools={body['tool_calls']} proposals={len(body['proposals'])}")
        print(f"     reply: {body['reply'][:200]}")

    print("7. admin usage stats")
    if args.admin_email and args.admin_password:
        r = c.post("/auth/login", json={"email": args.admin_email, "password": args.admin_password})
        Check.ok(r.status_code == 200, "admin login", r.text)
        admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
        time.sleep(3)  # let usage events flow through Kafka and get flushed
        stats = c.get("/admin/stats?minutes=10", headers=admin).json()
        services = {e["service"] for e in stats["endpoints"]}
        Check.ok({"auth", "transactions", "budget", "benchmark", "assistant"} <= services,
                 "usage stats cover all services", services)
        print(f"     {stats['totals']['count']} requests recorded, p95 {stats['totals']['p95_ms']} ms")
    else:
        print("  (skipped: no admin credentials)")

    print(f"\n{'ALL PASSED' if Check.failures == 0 else f'{Check.failures} FAILED'}")
    return 1 if Check.failures else 0


if __name__ == "__main__":
    sys.exit(main())
