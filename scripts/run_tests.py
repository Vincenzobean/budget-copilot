"""Run every service's unit tests (each service is its own pytest project).

    python scripts/run_tests.py
Exits non-zero if any suite fails.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUITES = ["common", "auth", "transactions", "budget", "benchmark", "assistant", "admin"]


def main() -> int:
    failed = []
    for name in SUITES:
        cwd = ROOT / "services" / name
        args = [sys.executable, "-m", "pytest", "-q", "-p", "no:warnings"]
        if name == "common":
            args.append("tests")
        result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
        summary = (result.stdout.strip().splitlines() or ["(no output)"])[-1]
        print(f"{name:<13} {summary}")
        if result.returncode != 0:
            failed.append(name)
            print(result.stdout[-3000:], result.stderr[-2000:], sep="\n")
    print("\nALL SUITES PASSED" if not failed else f"\nFAILED: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
