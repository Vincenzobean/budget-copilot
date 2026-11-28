"""Turn run_load.py results into charts + a markdown table for the performance report.

    python loadtest/analyze.py                       # every label under loadtest/results
    python loadtest/analyze.py k3s-1-replica k3s-3-replicas

Writes docs/perf/latency_vs_users.png, docs/perf/throughput_vs_users.png,
docs/perf/endpoints_<label>.png and docs/perf/results.md.
"""
import csv
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
OUT = HERE.parent / "docs" / "perf"
COLORS = ["#2f6f5e", "#c2410c", "#2563eb", "#9333ea", "#b7791f"]


def load(label: str) -> list[dict]:
    rows = []
    for f in sorted(RESULTS.joinpath(label).glob("users_*_stats.csv"),
                    key=lambda p: int(re.search(r"users_(\d+)", p.name).group(1))):
        users = int(re.search(r"users_(\d+)", f.name).group(1))
        with f.open(newline="") as fh:
            for r in csv.DictReader(fh):
                rows.append({
                    "users": users, "name": r["Name"], "requests": int(r["Request Count"]),
                    "failures": int(r["Failure Count"]), "rps": float(r["Requests/s"]),
                    "p50": float(r["50%"] or 0), "p95": float(r["95%"] or 0), "p99": float(r["99%"] or 0),
                    "avg": float(r["Average Response Time"] or 0),
                })
    return rows


def main(labels: list[str]) -> int:
    labels = labels or sorted(p.name for p in RESULTS.iterdir() if p.is_dir())
    if not labels:
        print("no results found; run run_load.py first")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    data = {label: load(label) for label in labels}

    # Aggregate latency / throughput vs users, one line per label
    fig, ax = plt.subplots(figsize=(8, 4.5))
    fig2, ax2 = plt.subplots(figsize=(8, 4.5))
    for i, (label, rows) in enumerate(data.items()):
        agg = [r for r in rows if r["name"] == "Aggregated"]
        users = [r["users"] for r in agg]
        c = COLORS[i % len(COLORS)]
        ax.plot(users, [r["p50"] for r in agg], "o-", color=c, label=f"{label} p50")
        ax.plot(users, [r["p95"] for r in agg], "s--", color=c, label=f"{label} p95")
        ax2.plot(users, [r["rps"] for r in agg], "o-", color=c, label=label)
    ax.set(xlabel="Concurrent users", ylabel="Response time (ms)", title="Latency under load (all endpoints)")
    ax2.set(xlabel="Concurrent users", ylabel="Requests / second", title="Throughput under load")
    for a, f, name in [(ax, fig, "latency_vs_users.png"), (ax2, fig2, "throughput_vs_users.png")]:
        a.grid(alpha=0.3)
        a.legend()
        f.tight_layout()
        f.savefig(OUT / name, dpi=150)

    # Per-endpoint p95 at each load level, per label
    for label, rows in data.items():
        fig, ax = plt.subplots(figsize=(8, 4.5))
        names = sorted({r["name"] for r in rows if r["name"] != "Aggregated" and "register" not in r["name"]
                        and "[PUT]" not in r["name"]})
        for i, name in enumerate(names):
            pts = [r for r in rows if r["name"] == name]
            ax.plot([r["users"] for r in pts], [r["p95"] for r in pts], "o-", color=COLORS[i % len(COLORS)]
                    if i < len(COLORS) else None, label=name)
        ax.set(xlabel="Concurrent users", ylabel="p95 response time (ms)", title=f"p95 by endpoint - {label}")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(OUT / f"endpoints_{label}.png", dpi=150)

    # Markdown table
    lines = ["| Run | Users | Requests | Failures | Req/s | p50 (ms) | p95 (ms) | p99 (ms) |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for label, rows in data.items():
        for r in (r for r in rows if r["name"] == "Aggregated"):
            lines.append(f"| {label} | {r['users']} | {r['requests']:,} | {r['failures']} | {r['rps']:.1f} | "
                         f"{r['p50']:.0f} | {r['p95']:.0f} | {r['p99']:.0f} |")
    (OUT / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\ncharts written to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
