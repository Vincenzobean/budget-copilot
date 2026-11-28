"""Step-load test: run Locust headless at increasing user counts and save per-stage stats.

    python loadtest/prepare_users.py --host http://localhost:8080 --count 200   # once per hour
    python loadtest/run_load.py --host http://localhost:8080 --label compose-1x
    python loadtest/run_load.py --host http://localhost:8080 --label auth-1x --scenario auth
    python loadtest/run_load.py --host https://<ec2-host> --label k3s-1-replica --users 10 25 50 100 200
    # scale up, then run again with a new label:
    kubectl -n budget-copilot scale deploy/transactions deploy/budget deploy/auth --replicas=3
    python loadtest/run_load.py --host https://<ec2-host> --label k3s-3-replicas

Results land in loadtest/results/<label>/users_<N>_stats.csv (Locust's CSV format).
Then run analyze.py to produce charts and a markdown table for the report.
"""
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--host", required=True)
    p.add_argument("--label", required=True, help="e.g. k3s-1-replica")
    p.add_argument("--users", type=int, nargs="+", default=[10, 25, 50, 100, 200])
    p.add_argument("--duration", default="60s", help="time at each user level")
    p.add_argument("--spawn-rate", type=int, default=20)
    p.add_argument("--scenario", choices=["app", "auth"], default="app",
                   help="app = steady-state API mix; auth = repeated logins (bcrypt CPU-bound)")
    args = p.parse_args()
    user_class = "AppUser" if args.scenario == "app" else "AuthUser"

    out = HERE / "results" / args.label
    out.mkdir(parents=True, exist_ok=True)
    for users in args.users:
        print(f"==> {args.label}: {users} users for {args.duration}", flush=True)
        cmd = [sys.executable, "-m", "locust", "-f", str(HERE / "locustfile.py"), "--headless",
               "--host", args.host, "-u", str(users), "-r", str(args.spawn_rate), "-t", args.duration,
               "--csv", str(out / f"users_{users}"), "--only-summary", "--reset-stats", user_class]
        result = subprocess.run(cmd, capture_output=True, text=True)
        tail = [line for line in result.stderr.splitlines() if "Aggregated" in line]
        print("   ", tail[-1].strip() if tail else result.stderr[-400:])
    print(f"done -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
