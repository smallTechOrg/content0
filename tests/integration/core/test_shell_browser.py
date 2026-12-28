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

NAV = ["calendar", "add", "create", "review", "library", "brand", "properties", "performance", "connections"]
MORE = {"properties", "performance", "connections"}     # behind "More" (Phase 3, P3-A)


def nav_link(container, key: str):  # type: ignore[no-untyped-def]
    """The link for ``key``; the "More" group is opened first when the link sits behind it."""
    if key in MORE and container.get_by_test_id("nav-more-items").count() == 0:
        container.get_by_test_id("nav-more").click()
    return container.get_by_test_id(f"nav-{key}")
# Phase 2 screens show their placeholder (a stub page) until their slice replaces it with the real screen,
# whose root carries data-testid "<key>-page" and the same heading (ui.md › Later phases).
PHASE2_SCREENS = {"calendar", "review", "properties", "performance"}   # performance: Phase 4
STUBS = {
    "calendar": ("Calendar", "Themes, cadence, slots and the weekly batch.", "Coming in phase 2"),
    "review": ("Review", "The review queue for the content head.", "Coming in phase 2"),
    "properties": ("Properties", "Your website, blog and social accounts: what was said, what to repurpose.",
                   "Coming in phase 2"),
    "performance": ("Performance", "Results per post and channel.", "Coming in phase 4"),
}
# With no brand yet, every real screen has a state of its own (deep links are served by the API process).
SCREENS = {"/setup": "quickstart", "/setup?advanced=1": "setup-wizard", "/create": "empty-state",
           "/add": "add-no-brand", "/library": "library-empty"}
# An id that does not exist: the screen says so. The API's 404 for exactly that id is what Chrome reports.
UNKNOWN = {"/posts/po_x": ("post-not-found", "/api/posts/po_x"), "/brands/br_x": ("brand-error", "/api/brands/br_x")}
REAL_SCREEN = ", ".join(f"[data-testid={name}]" for name in ("stub-page", "quickstart", "setup-wizard", "empty-state",
                                                             "library-empty", "add-no-brand", "calendar-page",
                                                             "review-page",
                                                             "properties-page", "performance-page",
                                                             "connections-page"))


NO_KEYS = {"CONTENT0_ZERNIO_API_KEY": " ", "CONTENT0_ZERNIO_API_BASE": "http://127.0.0.1:9/api/v1",
           "CONTENT0_FIGMA_TOKEN": " ", "CONTENT0_FIGMA_API_BASE": "http://127.0.0.1:9/v1"}


@pytest.fixture(scope="module")
def server() -> Iterator[Server]:
    if not (Path(REPO_ROOT) / "frontend" / "dist" / "index.html").is_file():
        pytest.fail("frontend/dist is missing: run `ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build`")
    # Making posts with the agent is on here (A233), so every screen is reachable; its default, off, has a test below.
    # A Zernio key in .env would connect the publisher (and must never be used by a test): blank it (whitespace,
    # since an empty value is ignored) and point the base at a port nobody answers on.
    with running_server({**NO_KEYS, "CONTENT0_CREATE_ENABLED": "true"}) as running:
        yield running


class Watch:
    """Collects what must never happen on a page."""

    def __init__(self, page) -> None:  # type: ignore[no-untyped-def]
        self.problems: list[str] = []
        self.expected_404: set[str] = set()      # API paths asked for on purpose with an id that does not exist
        page.on("console", self._console)
        page.on("pageerror", lambda error: self.problems.append(f"page error: {error}"))
        page.on("dialog", self._dialog)

    def _console(self, message) -> None:  # type: ignore[no-untyped-def]
        if message.type != "error":
            return
        url = (message.location or {}).get("url", "")
        if "404" in message.text and any(url.endswith(path) for path in self.expected_404):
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
            page.wait_for_url("**/setup")                       # no brand yet: "/" goes to the quick start
            expect(page.get_by_test_id("quickstart")).to_be_visible()
            expect(page.get_by_test_id("quickstart-name")).to_be_visible()
            expect(page.get_by_test_id("setup-advanced")).to_be_visible()    # the wizard is behind it
            expect(page.get_by_test_id("feature-placeholder")).to_have_count(0)
            expect(page.get_by_test_id("sidebar")).to_be_visible()
            expect(page.get_by_test_id("nav-menu-button")).to_be_hidden()
            expect(page.get_by_test_id("brand-switcher")).to_be_visible()
            # the notifications bell: no unread count yet, opens a small list, closes with Escape
            expect(page.get_by_test_id("bell")).to_be_visible()
            expect(page.get_by_test_id("bell-count")).to_have_count(0)
            page.get_by_test_id("bell").click()
            expect(page.get_by_test_id("bell-panel")).to_be_visible()
            expect(page.get_by_test_id("bell-empty")).to_have_text("No notifications yet.")
            page.keyboard.press("Escape")
            expect(page.get_by_test_id("bell-panel")).to_have_count(0)
            for key in NAV:
                expect(nav_link(page.get_by_test_id("sidebar"), key)).to_be_visible()

            for key, (title, text, phase) in STUBS.items():
                nav_link(page.get_by_test_id("sidebar"), key).click()
                if key in PHASE2_SCREENS:
                    screen = page.locator(f"[data-testid=stub-page], [data-testid={key}-page]").first
                    expect(screen.get_by_role("heading", name=title).first).to_be_visible()
                    if screen.get_attribute("data-testid") != "stub-page":
                        continue                                   # the real screen of a Phase 2 slice
                stub = page.get_by_test_id("stub-page")
                expect(stub.get_by_role("heading", name=title)).to_be_visible()
                expect(stub).to_contain_text(text)
                expect(stub.get_by_test_id("stub-phase")).to_have_text(phase)
            # Connections (P3-C): the real page lists Google Drive and Docs and Figma with their state, and no network
            nav_link(page.get_by_test_id("sidebar"), "connections").click()
            connections = page.get_by_test_id("connections-page")
            expect(connections.get_by_role("heading", name="Connections")).to_be_visible()
            expect(page.get_by_test_id("stub-page")).to_have_count(0)
            for key, name in (("google", "Google Drive and Docs"), ("figma", "Figma")):
                row = page.get_by_test_id(f"connection-{key}")
                expect(row).to_contain_text(name)
                expect(row).to_contain_text("Not connected")
                expect(row).to_have_attribute("data-state", "not_connected")
            expect(page.get_by_test_id("connection-google-reason")).not_to_be_empty()      # the reason, in words
            expect(page.get_by_test_id("connections-always")).to_contain_text("always work")
            expect(page.get_by_test_id("publisher-line")).to_have_text(
                "Publisher: none connected. Post from the ready-to-post pack on any approved post.")
            listed = page.get_by_test_id("connections-list").inner_text().lower()
            assert not any(network in listed for network in ("linkedin", "instagram", "twitter"))

            for path, screen in SCREENS.items():                 # deep links are served by the API process
                page.goto(server.base_url + path)
                expect(page.get_by_test_id(screen)).to_be_visible()
                expect(page.get_by_test_id("feature-placeholder")).to_have_count(0)
            for path, (screen, api_path) in UNKNOWN.items():
                watch.expected_404 = {api_path}
                page.goto(server.base_url + path)
                expect(page.get_by_test_id(screen)).to_be_visible()
            watch.expected_404 = set()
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
            phone.get_by_test_id("bell").click()
            expect(phone.get_by_test_id("bell-panel")).to_be_visible()
            assert overflow(phone) <= 0, "horizontal overflow with the notifications open at 390 px"
            phone.get_by_test_id("bell").click()
            expect(phone.get_by_test_id("bell-panel")).to_have_count(0)
            for key in NAV:
                phone.get_by_test_id("nav-menu-button").click()
                menu = phone.get_by_test_id("mobile-nav")
                expect(menu).to_be_visible()
                assert overflow(phone) <= 0, "horizontal overflow with the menu open at 390 px"
                nav_link(menu, key).click()
                expect(menu).to_be_hidden()                       # the menu closes after navigating
                expect(phone.locator(REAL_SCREEN).first).to_be_visible()
                assert overflow(phone) <= 0, f"horizontal overflow on {key} at 390 px"
            phone.set_viewport_size({"width": 360, "height": 740})
            phone.goto(server.base_url + "/connections")
            expect(phone.get_by_test_id("connections-page")).to_be_visible()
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
                "The AI model is not set up, so nothing can be written or imported yet. Set CONTENT0_LLM_BASE_URL, "
                "CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env and restart.")
            assert overflow(page) <= 0
            assert watch.problems == []
        finally:
            browser.close()


def test_with_making_posts_switched_off_its_screens_are_not_offered() -> None:
    """A233: the default. The Calendar and "Add posts" lead; /create says it is off; nothing links to it."""
    from playwright.sync_api import expect, sync_playwright

    with running_server({**NO_KEYS, "CONTENT0_CREATE_ENABLED": "false"}) as off, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844})
            watch = Watch(page)
            page.goto(off.base_url + "/library")
            page.get_by_test_id("nav-menu-button").click()
            menu = page.get_by_test_id("mobile-nav")
            for key in ("calendar", "add", "connections"):
                expect(menu.get_by_test_id(f"nav-{key}")).to_be_visible()
            more = menu.get_by_test_id("nav-more-items")         # /library is in it, so it is open here
            for key in ("review", "library", "performance", "properties", "brand"):
                expect(more.get_by_test_id(f"nav-{key}")).to_be_visible()
            expect(menu.get_by_test_id("nav-create")).to_have_count(0)
            expect(page.get_by_test_id("library-new")).to_have_count(0)
            page.goto(off.base_url + "/create")
            expect(page.get_by_test_id("create-off")).to_be_visible()
            assert overflow(page) <= 0
            assert watch.problems == []
        finally:
            browser.close()
