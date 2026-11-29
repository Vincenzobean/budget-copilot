"""Capture report screenshots of every page with Playwright.

    pip install playwright
    python scripts/screenshots.py --base http://localhost:8080             # uses installed Edge
    python scripts/screenshots.py --base https://<host> --browser chromium  # after `playwright install chromium`

Logs in as the demo user (run seed_demo.py first) and, for the admin page, as the admin from
ADMIN_EMAIL / ADMIN_PASSWORD (.env). Writes PNGs to docs/img/.
"""
import argparse
import os
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "img"
sys.path.insert(0, str(ROOT / "scripts"))
from seed_demo import DEFAULT_EMAIL, DEFAULT_PASSWORD  # noqa: E402
from smoke_test import load_dotenv  # noqa: E402


def login(page: Page, base: str, email: str, password: str) -> None:
    page.goto(base)
    page.evaluate("sessionStorage.clear()")
    page.goto(base)
    page.fill("input[type=email]", email)
    page.fill("input[type=password]", password)
    page.click("button.primary")
    page.wait_for_selector("header.topbar")


def shot(page: Page, name: str, full_page: bool = True) -> None:
    page.wait_for_load_state("networkidle")
    viewport = page.viewport_size
    if full_page:
        # A full_page screenshot briefly resizes the viewport, which makes Recharts' responsive
        # charts re-run their line animation and get captured empty. Resize first, then wait.
        height = page.evaluate("document.documentElement.scrollHeight")
        page.set_viewport_size({"width": viewport["width"], "height": max(height, viewport["height"])})
    page.wait_for_timeout(2500)  # let chart animations finish (Recharts default is 1.5 s)
    path = OUT / f"{name}.png"
    page.screenshot(path=str(path), full_page=full_page)
    page.set_viewport_size(viewport)
    print(f"  {path.relative_to(ROOT)}")


def main() -> int:
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://localhost:8080")
    p.add_argument("--browser", choices=["msedge", "chrome", "chromium"], default="msedge")
    p.add_argument("--chat", default="My car needed a $600 repair this week. Can you rebalance my budget?")
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        launch = {} if args.browser == "chromium" else {"channel": args.browser}
        browser = pw.chromium.launch(**launch)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        page = ctx.new_page()

        page.goto(args.base)
        shot(page, "01-login", full_page=False)
        login(page, args.base, DEFAULT_EMAIL, DEFAULT_PASSWORD)
        for i, (hash_, name) in enumerate([("dashboard", "dashboard"), ("transactions", "transactions"),
                                           ("budgets", "budgets"), ("compare", "compare")], start=2):
            page.goto(f"{args.base}/#{hash_}")
            shot(page, f"0{i}-{name}")

        page.goto(f"{args.base}/#assistant")
        page.click("text=+ New chat")
        page.fill(".composer input", args.chat)
        page.click(".composer button")
        page.wait_for_selector(".msg.assistant .bubble:not(.typing)", timeout=180_000)
        page.wait_for_timeout(500)
        shot(page, "06-copilot-rebalance", full_page=False)
        if page.locator("text=Apply this plan").count():
            page.click("text=Apply this plan")
            page.wait_for_selector("text=Applied to your", timeout=15_000)
            shot(page, "07-copilot-applied", full_page=False)

        email, password = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
        if email and password:
            login(page, args.base, email, password)
            page.goto(f"{args.base}/#admin")
            shot(page, "08-admin-usage-stats")
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
