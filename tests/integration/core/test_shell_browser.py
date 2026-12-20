"""The shell in a real browser, against the documented run command serving the built app.

Fails on any JS console error, page error, blocking dialog, or horizontal overflow at phone width.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts.boot_check import REPO_ROOT, Server, running_server

pytestmark = pytest.mark.browser

NAV = ["create", "library", "brand", "calendar", "review", "properties", "performance", "connections"]
STUBS = {
    "calendar": ("Calendar", "Themes, cadence, slots and the weekly batch.", "Coming in phase 2"),
    "review": ("Review", "The review queue for the content head.", "Coming in phase 2"),
    "properties": ("Properties", "Your website, blog and social accounts: what was said, what to repurpose.",
                   "Coming in phase 2"),
    "performance": ("Performance", "Results per post and channel.", "Coming in phase 4"),
    "connections": ("Connections", "Connections come through Zer0 in phase 3.", "Coming in phase 3"),
}
PLACEHOLDERS = {"/setup": "setup", "/create": "create", "/library": "library", "/posts/po_x": "posts",
                "/brands/br_x": "brands"}


@pytest.fixture(scope="module")
def server() -> Iterator[Server]:
    if not (Path(REPO_ROOT) / "frontend" / "dist" / "index.html").is_file():
        pytest.fail("frontend/dist is missing: run `ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build`")
    with running_server() as running:
        yield running


class Watch:
    """Collects what must never happen on a page."""

    def __init__(self, page) -> None:  # type: ignore[no-untyped-def]
        self.problems: list[str] = []
        page.on("console", self._console)
        page.on("pageerror", lambda error: self.problems.append(f"page error: {error}"))
        page.on("dialog", self._dialog)

    def _console(self, message) -> None:  # type: ignore[no-untyped-def]
        if message.type != "error":
            return
        # Until slice P1-A adds GET /api/brands the brand list answers 404, which Chrome reports as a console
        # error; the shell treats it as "no brand yet". Nothing else is excused.
        url = (message.location or {}).get("url", "")
        if "/api/brands?" in url and "404" in message.text:
            return
        self.problems.append(f"console error: {message.text} ({url})")

    def _dialog(self, dialog) -> None:  # type: ignore[no-untyped-def]
        self.problems.append(f"blocking dialog: {dialog.type} {dialog.message}")
        dialog.dismiss()


def overflow(page) -> int:  # type: ignore[no-untyped-def]
    return page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")


def test_the_shell_works_on_desktop_and_at_phone_width(server: Server) -> None:
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            # --- desktop -----------------------------------------------------------------------------
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            watch = Watch(page)
            page.goto(server.base_url + "/")
            expect(page.get_by_test_id("dev-mode-badge")).to_have_text("Developer mode · tenant local")
            page.wait_for_url("**/setup")                       # no brand yet: "/" goes to the wizard
            expect(page.get_by_test_id("feature-placeholder")).to_have_attribute("data-feature", "setup")
            expect(page.get_by_test_id("sidebar")).to_be_visible()
            expect(page.get_by_test_id("nav-menu-button")).to_be_hidden()
            expect(page.get_by_test_id("brand-switcher")).to_be_visible()
            for key in NAV:
                expect(page.get_by_test_id("sidebar").get_by_test_id(f"nav-{key}")).to_be_visible()

            for key, (title, text, phase) in STUBS.items():
                page.get_by_test_id("sidebar").get_by_test_id(f"nav-{key}").click()
                stub = page.get_by_test_id("stub-page")
                expect(stub.get_by_role("heading", name=title)).to_be_visible()
                expect(stub).to_contain_text(text)
                expect(stub.get_by_test_id("stub-phase")).to_have_text(phase)
            # the Connections stub lists Google Drive and Figma as not connected, and no network
            expect(page.get_by_test_id("connection-google")).to_contain_text("Not connected")
            expect(page.get_by_test_id("connection-google")).to_contain_text("Connections come through Zer0 (phase 3)")
            expect(page.get_by_test_id("connection-figma")).to_contain_text("Not connected")
            expect(page.get_by_test_id("publisher-line")).to_have_text(
                "Publisher: none connected. Post from the ready-to-post pack on any approved post.")
            listed = page.get_by_test_id("connections-list").inner_text().lower()
            assert not any(network in listed for network in ("linkedin", "instagram", "twitter"))

            for path, feature in PLACEHOLDERS.items():           # deep links are served by the API process
                page.goto(server.base_url + path)
                expect(page.get_by_test_id("feature-placeholder")).to_have_attribute("data-feature", feature)
            page.goto(server.base_url + "/no/such/page")
            expect(page.get_by_test_id("not-found")).to_be_visible()
            assert overflow(page) <= 0
            page.close()

            # --- phone width --------------------------------------------------------------------------
            phone = browser.new_page(viewport={"width": 390, "height": 844})
            phone_watch = Watch(phone)
            phone.goto(server.base_url + "/library")
            expect(phone.get_by_test_id("dev-mode-badge")).to_be_visible()
            expect(phone.get_by_test_id("sidebar")).to_be_hidden()
            expect(phone.get_by_test_id("nav-menu-button")).to_be_visible()
            assert overflow(phone) <= 0, "horizontal overflow on /library at 390 px"
            for key in NAV:
                phone.get_by_test_id("nav-menu-button").click()
                menu = phone.get_by_test_id("mobile-nav")
                expect(menu).to_be_visible()
                assert overflow(phone) <= 0, "horizontal overflow with the menu open at 390 px"
                menu.get_by_test_id(f"nav-{key}").click()
                expect(menu).to_be_hidden()                       # the menu closes after navigating
                expect(phone.locator("[data-testid=stub-page], [data-testid=feature-placeholder]")).to_be_visible()
                assert overflow(phone) <= 0, f"horizontal overflow on {key} at 390 px"
            phone.set_viewport_size({"width": 360, "height": 740})
            phone.goto(server.base_url + "/connections")
            expect(phone.get_by_test_id("stub-page")).to_be_visible()
            assert overflow(phone) <= 0, "horizontal overflow on /connections at 360 px"
            phone.close()

            assert watch.problems == []
            assert phone_watch.problems == []
        finally:
            browser.close()


def test_the_banner_shows_when_the_llm_gateway_is_not_configured(server: Server) -> None:
    from playwright.sync_api import expect, sync_playwright

    def without_llm(route) -> None:  # type: ignore[no-untyped-def]
        response = route.fetch()
        body = response.json()
        body["data"]["llm_configured"] = False
        route.fulfill(response=response, body=json.dumps(body))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844})
            watch = Watch(page)
            page.route("**/api/session", without_llm)
            page.goto(server.base_url + "/calendar")
            expect(page.get_by_test_id("llm-banner")).to_have_text(
                "The LLM gateway is not configured. Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and "
                "CONTENT0_LLM_MODEL in .env and restart.")
            assert overflow(page) <= 0
            assert watch.problems == []
        finally:
            browser.close()
