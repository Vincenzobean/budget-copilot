"""Download each service's OpenAPI spec from a running deployment into docs/openapi/.

    python scripts/export_openapi.py --base http://localhost:8080
"""
import argparse
import json
from pathlib import Path

import httpx

SERVICES = {"auth": "/auth", "transactions": "/tx", "budget": "/budgets", "benchmark": "/benchmark",
            "assistant": "/assistant", "admin": "/admin"}
OUT = Path(__file__).resolve().parent.parent / "docs" / "openapi"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://localhost:8080")
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, prefix in SERVICES.items():
        spec = httpx.get(f"{args.base}{prefix}/openapi.json", timeout=30).raise_for_status().json()
        (OUT / f"{name}.json").write_text(json.dumps(spec, indent=2))
        paths = sum(len(v) for v in spec["paths"].values())
        print(f"{name:<13} {paths:>2} operations -> {OUT / (name + '.json')}")


if __name__ == "__main__":
    main()
