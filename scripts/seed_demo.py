"""Seed a demo account with ~4 months of realistic data, for demos and screenshots.

    python scripts/seed_demo.py --base http://localhost:8080
    python scripts/seed_demo.py --base https://<host> --email demo@example.com --password ...

Re-running with --reset deletes the demo account's transactions first, so the demo
starts from the same state every time.
"""
import argparse
import calendar
import random
import sys
from datetime import date

import httpx

DEFAULT_EMAIL = "demo@budgetcopilot.dev"
DEFAULT_PASSWORD = "demo-password-123"  # demo account only; never a real credential
PROFILE = {"display_name": "Alex (demo)", "age_bracket": "25_34", "region": "midwest",
           "occupation": "technical_sales_clerical", "household_size": 1}

RECURRING = [  # kind, category, amount, day of month, description
    ("income", "salary", 2150.00, 1, "Paycheck - Acme Corp"),
    ("income", "salary", 2150.00, 15, "Paycheck - Acme Corp"),
    ("expense", "housing", 1250.00, 1, "Rent"),
    ("expense", "utilities", 85.00, 8, "Electric"),
    ("expense", "utilities", 65.00, 12, "Internet"),
    ("expense", "utilities", 45.00, 20, "Phone"),
    ("expense", "insurance", 120.00, 5, "Car insurance"),
    ("expense", "debt", 220.00, 18, "Student loan"),
    ("expense", "entertainment", 23.00, 22, "Streaming subscriptions"),
    ("expense", "savings", 200.00, 2, "Transfer to savings"),
]
VARIABLE = [  # category, descriptions, (min, max), times per month
    ("food_home", ["Grocery store", "Farmers market", "Costco"], (35, 140), 6),
    ("food_away", ["Coffee shop", "Lunch", "Pizza night", "Takeout", "Brunch"], (8, 65), 9),
    ("transportation", ["Gas", "Parking", "Rideshare"], (12, 55), 5),
    ("entertainment", ["Movies", "Concert tickets", "Bowling"], (15, 70), 2),
    ("apparel", ["Clothing"], (25, 90), 1),
    ("personal_care", ["Haircut", "Pharmacy"], (15, 45), 2),
    ("healthcare", ["Copay"], (25, 40), 1),
]
BUDGET = {"housing": 1250, "utilities": 200, "food_home": 450, "food_away": 300, "transportation": 220,
          "healthcare": 80, "insurance": 120, "entertainment": 150, "apparel": 80, "personal_care": 70,
          "debt": 220, "savings": 400, "other": 50}


def month_starts(n: int) -> list[date]:
    today = date.today()
    out = []
    y, m = today.year, today.month
    for _ in range(n):
        out.append(date(y, m, 1))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return list(reversed(out))


def build_transactions(rng: random.Random) -> list[dict]:
    today = date.today()
    txs = []
    for start in month_starts(4):
        last_day = calendar.monthrange(start.year, start.month)[1]
        current = start.month == today.month and start.year == today.year
        limit_day = today.day if current else last_day
        for kind, cat, amt, day, desc in RECURRING:
            if day <= limit_day:
                txs.append({"kind": kind, "category": cat, "amount": f"{amt:.2f}", "description": desc,
                            "occurred_on": date(start.year, start.month, day).isoformat()})
        for cat, descs, (lo, hi), times in VARIABLE:
            n = max(1, round(times * limit_day / last_day)) if current else times
            for _ in range(n):
                txs.append({"kind": "expense", "category": cat, "amount": f"{rng.uniform(lo, hi):.2f}",
                            "description": rng.choice(descs),
                            "occurred_on": date(start.year, start.month, rng.randint(1, limit_day)).isoformat()})
    # Mark only the newest occurrence of each bill/paycheck as monthly: it's the template the
    # projection repeats forward. Marking every occurrence would double count.
    bills = {(cat, desc, day) for _, cat, _, day, desc in RECURRING}
    seen = set()
    for t in sorted(txs, key=lambda t: t["occurred_on"], reverse=True):
        key = (t["category"], t.get("description"), date.fromisoformat(t["occurred_on"]).day)
        t["recurrence"] = "monthly" if key in bills and key not in seen else "none"
        seen.add(key)
    return txs


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://localhost:8080")
    p.add_argument("--email", default=DEFAULT_EMAIL)
    p.add_argument("--password", default=DEFAULT_PASSWORD)
    p.add_argument("--reset", action="store_true", help="delete the account's existing transactions first")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()
    c = httpx.Client(base_url=args.base, timeout=60)

    r = c.post("/auth/login", json={"email": args.email, "password": args.password})
    if r.status_code == 401:
        r = c.post("/auth/register", json={"email": args.email, "password": args.password, **PROFILE})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    c.patch("/auth/me", json=PROFILE, headers=h).raise_for_status()

    existing = c.get("/tx?limit=500", headers=h).json()
    if existing["total"] and not args.reset:
        print(f"{args.email} already has {existing['total']} transactions; use --reset to start over.")
        return 0
    while existing["items"]:
        for t in existing["items"]:
            c.delete(f"/tx/{t['id']}", headers=h)
        existing = c.get("/tx?limit=500", headers=h).json()

    txs = build_transactions(random.Random(args.seed))
    for t in txs:
        c.post("/tx", json=t, headers=h).raise_for_status()
    for start in month_starts(4):
        c.put(f"/budgets/{start:%Y-%m}", json={"limits": BUDGET}, headers=h).raise_for_status()

    print(f"Seeded {len(txs)} transactions and 4 months of budgets for {args.email}")
    print(f"Log in at {args.base} with {args.email} / {args.password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
