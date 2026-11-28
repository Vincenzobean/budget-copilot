"""BLS Consumer Expenditure Survey (CE) client.

Series ID format: CXU + item code + demographic code + characteristic code + M (mean)
e.g. CXUFOODAWAYLB0403M = "Food away from home", Age of reference person, 25-34, mean.
Codes verified against https://download.bls.gov/pub/time.series/cx/ (cx.item,
cx.demographics, cx.characteristics). Values are annual dollars per consumer unit
(household), not per person.

Run as a script to refresh the bundled fallback CSV:
    python -m app.bls            # writes app/data/ce_seed.csv
"""
import argparse
import csv
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

log = logging.getLogger("benchmark.bls")

API_URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
SEED_PATH = Path(__file__).resolve().parent / "data" / "ce_seed.csv"

# Our category -> CE item code. Categories with no clean CE equivalent are left out rather
# than compared against a misleading number: debt, savings, other, and insurance (CE's
# "personal insurance" is life insurance, while users file car insurance there).
ITEMS: dict[str, str] = {
    "total": "TOTALEXP",
    "housing": "SHELTER",
    "utilities": "UTILS",
    "food_home": "FOODHOME",
    "food_away": "FOODAWAY",
    "transportation": "TRANS",
    "healthcare": "HEALTH",
    "entertainment": "ENTRTAIN",
    "apparel": "APPAREL",
    "education": "EDUCATN",
    "personal_care": "PERSCARE",
}
# "Average number of persons in consumer unit", used to size-adjust peer spending.
PERSONS_ITEM = "980010"
PERSONS = "_persons"

# dimension -> (CE demographic code, {our group key: (characteristic code, label)})
DIMENSIONS: dict[str, tuple[str, dict[str, tuple[str, str]]]] = {
    "all": ("LB01", {"all": ("01", "All U.S. households")}),
    "age": ("LB04", {
        "under_25": ("02", "Under 25"),
        "25_34": ("03", "Age 25-34"),
        "35_44": ("04", "Age 35-44"),
        "45_54": ("05", "Age 45-54"),
        "55_64": ("06", "Age 55-64"),
        "65_plus": ("07", "Age 65+"),
    }),
    "region": ("LB11", {
        "northeast": ("02", "Northeast"),
        "midwest": ("03", "Midwest"),
        "south": ("04", "South"),
        "west": ("05", "West"),
    }),
    "occupation": ("LB12", {
        "self_employed": ("02", "Self-employed"),
        "managers_professionals": ("04", "Managers & professionals"),
        "technical_sales_clerical": ("05", "Technical, sales & clerical"),
        "service": ("06", "Service workers"),
        "construction_mechanics": ("07", "Construction & mechanics"),
        "operators_laborers": ("08", "Operators & laborers"),
        "retired": ("09", "Retired"),
    }),
}


@dataclass(frozen=True)
class SeriesSpec:
    series_id: str
    dimension: str
    group: str
    category: str


def all_series() -> list[SeriesSpec]:
    specs = []
    for dimension, (demo, groups) in DIMENSIONS.items():
        for group, (char, _label) in groups.items():
            for category, item in [*ITEMS.items(), (PERSONS, PERSONS_ITEM)]:
                specs.append(SeriesSpec(f"CXU{item}{demo}{char}M", dimension, group, category))
    return specs


def group_label(dimension: str, group: str) -> str:
    return DIMENSIONS[dimension][1][group][1]


def fetch(specs: list[SeriesSpec], api_key: str | None = None, start_year: int | None = None,
          end_year: int | None = None, client: httpx.Client | None = None) -> list[dict]:
    """Fetch the most recent annual value for every series. Unregistered callers get
    25 series per request (50 with a key), so requests are batched."""
    end_year = end_year or time.gmtime().tm_year
    start_year = start_year or end_year - 3
    batch = 50 if api_key else 25
    by_id = {s.series_id: s for s in specs}
    rows: list[dict] = []
    own_client = client is None
    client = client or httpx.Client(timeout=30)
    try:
        for i in range(0, len(specs), batch):
            payload = {"seriesid": [s.series_id for s in specs[i:i + batch]],
                       "startyear": str(start_year), "endyear": str(end_year)}
            if api_key:
                payload["registrationkey"] = api_key
            r = client.post(API_URL, json=payload)
            r.raise_for_status()
            body = r.json()
            if body.get("status") != "REQUEST_SUCCEEDED":
                raise RuntimeError(f"BLS API error: {body.get('message')}")
            for series in body["Results"]["series"]:
                annual = [d for d in series["data"] if d["period"] == "A01"]
                if not annual:
                    continue
                latest = max(annual, key=lambda d: int(d["year"]))
                spec = by_id[series["seriesID"]]
                rows.append({"dimension": spec.dimension, "group": spec.group, "category": spec.category,
                             "year": int(latest["year"]), "annual_mean": float(latest["value"]),
                             "series_id": spec.series_id})
    finally:
        if own_client:
            client.close()
    return rows


def read_seed(path: Path = SEED_PATH) -> list[dict]:
    wanted = {s.series_id for s in all_series()}
    with path.open(newline="") as f:
        return [{**row, "year": int(row["year"]), "annual_mean": float(row["annual_mean"])}
                for row in csv.DictReader(f) if row["series_id"] in wanted]


def write_seed(rows: list[dict], path: Path = SEED_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["dimension", "group", "category", "year", "annual_mean", "series_id"])
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: (r["dimension"], r["group"], r["category"])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download BLS CE benchmarks to CSV")
    parser.add_argument("--out", type=Path, default=SEED_PATH)
    parser.add_argument("--key", default=None, help="BLS API v2 registration key (optional)")
    args = parser.parse_args()
    data = fetch(all_series(), api_key=args.key)
    write_seed(data, args.out)
    print(f"wrote {len(data)} rows to {args.out}")
