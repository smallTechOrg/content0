"""Screenshot every page of the web app at desktop and phone width, on a throwaway server.

    uv run python scripts/screens.py data/screens/<name>

Starts its own server (temp database and files, never the developer database), saves one brand with the starter
design system through the API so pages have something to show, and writes ``<page>-desktop.png`` and
``<page>-phone.png`` for every route. Reports JS errors and horizontal overflow at 390 px; exits non-zero on either.
No LLM call is made.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from playwright.sync_api import Page, sync_playwright  # noqa: E402

from scripts.boot_check import running_server  # noqa: E402

ROUTES = ["/", "/setup", "/create", "/calendar", "/review", "/library", "/brand", "/properties",
          "/performance", "/connections", "/video"]


def seed(page: Page, base: str) -> str:
    """Save one brand with "Start with defaults" (no LLM) and return its id."""
    page.goto(f"{base}/setup")
    page.get_by_test_id("quickstart-name").fill("Screens brand")
    page.get_by_test_id("quickstart-defaults").click()
    page.wait_for_url("**/brands/**", timeout=30_000)
    return page.url.rstrip("/").split("/")[-1]


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/screens/latest")
    out.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    with running_server() as server, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        seeder = browser.new_page()
        brand_id = seed(seeder, server.base_url)
        seeder.close()
        for label, viewport in (("desktop", {"width": 1280, "height": 900}), ("phone", {"width": 390, "height": 844})):
            page = browser.new_page(viewport=viewport)
            page.on("pageerror", lambda error, lbl=label: problems.append(f"{lbl}: page error {error}"))
            page.on("console", lambda m, lbl=label: problems.append(f"{lbl}: console {m.text}")
                    if m.type == "error" else None)
            for route in ROUTES:
                target = f"/brands/{brand_id}" if route == "/brand" else route
                page.goto(f"{server.base_url}{target}")
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(400)
                name = route.strip("/") or "home"
                page.screenshot(path=str(out / f"{name}-{label}.png"), full_page=True)
                if label == "phone":
                    width = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                    if width > 0:
                        problems.append(f"phone: {route} overflows by {width}px")
            page.close()
        browser.close()
    for problem in problems:
        print("screens:", problem)
    print(f"screens: wrote {out.resolve()}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
