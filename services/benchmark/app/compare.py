"""Pure comparison logic: a user's monthly spending vs. BLS peer groups."""
import math
from collections import defaultdict

from budgetcommon.categories import EXPENSE_CATEGORIES

from .bls import ITEMS, PERSONS, group_label

PROFILE_DIMENSIONS = {"age": "age_bracket", "region": "region", "occupation": "occupation"}
# Healthcare is charted but kept out of insights: many people's premiums are deducted from
# pay before it reaches their account, so their recorded healthcare spend looks artificially low.
NO_INSIGHT = {"total", "healthcare"}
CAVEAT = ("BLS figures are average spending per household (consumer unit). They are adjusted to your "
          "household size with the square-root equivalence scale (spending ∝ √household size), then "
          "shown per month. Your numbers come from the transactions you've recorded.")


def user_monthly_average(history: list[dict]) -> dict[str, float]:
    """Average monthly expense per category across the given months (zeros included)."""
    months = len(history) or 1
    sums: dict[str, float] = defaultdict(float)
    for month in history:
        for c in month.get("by_category", []):
            if c["kind"] == "expense":
                sums[c["category"]] += float(c["total"])
                sums["total"] += float(c["total"])
    return {k: round(v / months, 2) for k, v in sums.items()}


def size_factor(user_size: int, peer_size: float | None) -> float:
    """Square-root equivalence scale: a household of n people needs about √n times the spending
    of a single person, so peer spending is scaled by √(user_size / peer_size)."""
    if not peer_size:
        return 1.0
    return math.sqrt(user_size / peer_size)


def build_comparison(profile: dict, history: list[dict], peers: dict[tuple[str, str], dict[str, float]],
                     year: int | None) -> dict:
    """peers: (dimension, group) -> {category: annual_mean, '_persons': avg household size}"""
    you = user_monthly_average(history)
    household = profile.get("household_size") or 1
    groups = {"all": "all"}
    for dimension, field in PROFILE_DIMENSIONS.items():
        if profile.get(field):
            groups[dimension] = profile[field]

    factors = {d: size_factor(household, peers.get((d, g), {}).get(PERSONS)) for d, g in groups.items()}
    categories = []
    for category in ITEMS:
        row = {"category": category,
               "label": "Total spending" if category == "total" else EXPENSE_CATEGORIES[category],
               "you": you.get(category, 0.0)}
        for dimension, group in groups.items():
            annual = peers.get((dimension, group), {}).get(category)
            row[dimension] = round(annual / 12 * factors[dimension], 2) if annual is not None else None
        categories.append(row)

    # One insight per category: the peer group with the largest relative difference.
    best: dict[str, dict] = {}
    for dimension, group in groups.items():
        if dimension == "all":
            continue
        label = group_label(dimension, group)
        for row in categories:
            peer = row.get(dimension)
            if row["category"] in NO_INSIGHT or not peer or peer < 25 or row["you"] == 0:
                continue
            diff = (row["you"] - peer) / peer
            if abs(diff) < 0.25:
                continue
            if row["category"] not in best or abs(diff) > abs(best[row["category"]]["pct_diff"]) / 100:
                direction = "more" if diff > 0 else "less"
                best[row["category"]] = {
                    "dimension": dimension,
                    "category": row["category"],
                    "pct_diff": round(diff * 100, 1),
                    "text": f"You spend {abs(diff) * 100:.0f}% {direction} on {row['label'].lower()} than "
                            f"comparable {label.lower()} households (${row['you']:,.0f} vs ${peer:,.0f}/mo).",
                }
    insights = sorted(best.values(), key=lambda i: abs(i["pct_diff"]), reverse=True)

    return {
        "data_year": year,
        "months_analyzed": len(history),
        "household_size": household,
        "household_size_assumed": not profile.get("household_size"),
        "groups": {d: {"key": g, "label": group_label(d, g),
                       "avg_household_size": peers.get((d, g), {}).get(PERSONS)} for d, g in groups.items()},
        "missing_profile_fields": [f for d, f in PROFILE_DIMENSIONS.items() if d not in groups]
                                  + ([] if profile.get("household_size") else ["household_size"]),
        "categories": categories,
        "insights": insights[:6],
        "caveat": CAVEAT,
    }
