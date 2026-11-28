"""Pure budgeting logic (no I/O) so it is easy to unit-test and reason about."""
import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from budgetcommon.categories import DISCRETIONARY

CENT = Decimal("0.01")
DAYS_PER_MONTH = Decimal("30.4375")


def q(x) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- status

def budget_status(limits: dict[str, Decimal], totals: list[tuple[str, str, Decimal]]) -> dict:
    """limits: category -> limit. totals: (category, kind, amount) for the month."""
    spent = {c: Decimal(a) for c, k, a in totals if k == "expense"}
    income = sum((Decimal(a) for _, k, a in totals if k == "income"), Decimal("0"))
    rows = []
    for category in sorted(set(limits) | set(spent)):
        limit = limits.get(category)
        s = spent.get(category, Decimal("0"))
        row = {"category": category, "limit": q(limit) if limit is not None else None, "spent": q(s)}
        if limit is not None:
            row["remaining"] = q(limit - s)
            row["pct_used"] = float(round(s / limit * 100, 1)) if limit > 0 else (100.0 if s else 0.0)
            # "full" = exactly used up (normal for fixed bills like rent); "warning" = close to the limit
            row["status"] = ("over" if s > limit else "full" if s == limit and s > 0
                             else "warning" if s >= limit * Decimal("0.85") else "ok")
        else:
            row.update(remaining=None, pct_used=None, status="unbudgeted")
        rows.append(row)
    expenses = sum(spent.values(), Decimal("0"))
    total_budgeted = sum(limits.values(), Decimal("0"))
    return {
        "categories": rows,
        "income": q(income),
        "expenses": q(expenses),
        "total_budgeted": q(total_budgeted),
        "surplus": q(income - expenses),             # actual money left this month
        "unallocated": q(income - total_budgeted),   # income not yet assigned to any budget
    }


# ---------------------------------------------------------------- projection

def _occurrences(start: date, recurrence: str, until: date):
    current = start
    n = 0
    while current < until:
        yield current
        n += 1
        if recurrence == "weekly":
            current = start + timedelta(weeks=n)
        else:
            months = n * (12 if recurrence == "yearly" else 1)
            idx = start.month - 1 + months
            y, m = start.year + idx // 12, idx % 12 + 1
            current = date(y, m, min(start.day, calendar.monthrange(y, m)[1]))


MONTHLY_FACTOR = {"weekly": Decimal(52) / Decimal(12), "monthly": Decimal(1), "yearly": Decimal(1) / Decimal(12)}


def project(recurring: list[dict], history: list[dict], days: int, today: date) -> dict:
    """Forecast the next `days` days.

    recurring: TxOut dicts with next_due/recurrence (fixed bills and paychecks).
    history:   MonthSummary dicts for recent full months (all transactions).

    Variable spending per (category, kind) = monthly average from history minus the
    monthly equivalent of recurring items in that category, floored at zero. This avoids
    double counting whether the user enters each month's rent by hand or records it
    once as a recurring item.
    """
    end = today + timedelta(days=days)
    upcoming = []
    by_category: dict[str, Decimal] = defaultdict(Decimal)
    income = expenses = Decimal("0")

    recurring_monthly: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for item in recurring:
        if not item.get("next_due"):
            continue
        recurring_monthly[(item["category"], item["kind"])] += (
            Decimal(str(item["amount"])) * MONTHLY_FACTOR.get(item["recurrence"], Decimal(1)))
        for when in _occurrences(date.fromisoformat(str(item["next_due"])), item["recurrence"], end):
            amt = Decimal(str(item["amount"]))
            upcoming.append({"date": when.isoformat(), "description": item.get("description", ""),
                             "category": item["category"], "kind": item["kind"], "amount": str(q(amt))})
            if item["kind"] == "income":
                income += amt
            else:
                expenses += amt
                by_category[item["category"]] += amt

    months = len(history) or 1
    scale = Decimal(days) / DAYS_PER_MONTH
    totals: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for month in history:
        for c in month.get("by_category", []):
            totals[(c["category"], c["kind"])] += Decimal(str(c["total"]))
    variable_out = {}
    for (category, kind), total in totals.items():
        monthly = max(total / months - recurring_monthly[(category, kind)], Decimal("0"))
        est = monthly * scale
        if est == 0:
            continue
        if kind == "income":
            income += est
        else:
            expenses += est
            by_category[category] += est
            variable_out[category] = str(q(est))

    upcoming.sort(key=lambda u: u["date"])
    return {
        "days": days,
        "start": today.isoformat(),
        "end": end.isoformat(),
        "expected_income": str(q(income)),
        "expected_expenses": str(q(expenses)),
        "expected_net": str(q(income - expenses)),
        "upcoming_recurring": upcoming,
        "variable_estimate_by_category": variable_out,
        "expenses_by_category": {c: str(q(v)) for c, v in sorted(by_category.items())},
        "basis_months": len(history),
    }


# ---------------------------------------------------------------- rebalancing

def propose_rebalance(status: dict, target_category: str, amount: Decimal) -> dict:
    """Cover a surprise `amount` in `target_category` without raising total spending.

    Order of funding sources:
      1. unallocated income (income that no budget claims yet)
      2. unspent room in discretionary categories, taken proportionally to what is left
    Essentials (housing, utilities, ...) are never cut. Anything still missing is
    reported as `uncovered` so the user/agent can decide (e.g. dip into savings).
    """
    amount = q(amount)
    needed = amount
    changes: dict[str, Decimal] = defaultdict(Decimal)
    notes = []

    unallocated = max(Decimal(status["unallocated"]), Decimal("0"))
    from_unallocated = min(unallocated, needed)
    if from_unallocated > 0:
        needed -= from_unallocated
        notes.append(f"Used {from_unallocated} of unallocated income.")

    rows = {r["category"]: r for r in status["categories"]}
    pool = {
        c: Decimal(rows[c]["remaining"])
        for c in DISCRETIONARY
        if c != target_category and c in rows and rows[c]["remaining"] is not None
        and Decimal(rows[c]["remaining"]) > 0
    }
    pool_total = sum(pool.values(), Decimal("0"))
    if needed > 0 and pool_total > 0:
        take_total = min(needed, pool_total)
        taken = Decimal("0")
        items = sorted(pool.items(), key=lambda kv: kv[1], reverse=True)
        for i, (category, room) in enumerate(items):
            # last one absorbs rounding so the cuts sum exactly to take_total
            cut = take_total - taken if i == len(items) - 1 else q(take_total * room / pool_total)
            cut = min(cut, room)
            if cut > 0:
                changes[category] -= cut
                taken += cut
        needed -= taken
        notes.append(f"Trimmed {q(taken)} from discretionary categories in proportion to their unspent budget.")

    covered = amount - needed
    changes[target_category] += amount  # raise the target's limit by the full surprise cost

    out = []
    for category, delta in changes.items():
        old = rows.get(category, {}).get("limit")
        old_d = Decimal(old) if old is not None else Decimal("0")
        out.append({"category": category, "old_limit": str(q(old_d)),
                    "new_limit": str(q(max(old_d + delta, Decimal("0")))), "delta": str(q(delta))})
    out.sort(key=lambda c: Decimal(c["delta"]), reverse=True)
    if needed > 0:
        notes.append(f"{q(needed)} could not be covered by trimming; consider savings or next month's income.")
    return {
        "target_category": target_category,
        "amount": str(amount),
        "covered": str(q(covered)),
        "uncovered": str(q(needed)),
        "changes": out,
        "notes": notes,
    }
