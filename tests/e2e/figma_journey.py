"""Premade posts from Figma, scheduled (A232-A236): ``uv run python tests/e2e/ui_smoke.py --journey figma``.

The way the product is used now, with making posts switched off, in a real browser against the fake Figma
(``tests/fakes/fake_figma_posts.py``) and the fake Zernio (``tests/fakes/fake_zernio.py``). Neither figma.com nor
zernio.com is called, and no LLM is needed. Every screen is also opened at 390 px.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, expect, sync_playwright

from scripts.boot_check import Server, running_server, stop
from tests.e2e.ui_smoke import (
    DESKTOP,
    NO_ZERNIO,
    PHONE,
    ZERNIO_KEY,
    ZERNIO_PAGE,
    ZERNIO_SECRET,
    Run,
    api,
    chain,
    finish,
    overflow,
    post_json,
    start_fake,
)
from tests.fakes.fake_figma_posts import FILE_URL, TOKEN

ZONE = "Asia/Calcutta"
CAPTIONS = ["What our pilots taught us in one year.\n\nThree numbers and one mistake.",
            "We launch on Monday. Come and see it."]
CAROUSEL = "Three lessons from the first hundred robots. Swipe."


def send(server: Server, method: str, path: str, body: dict[str, Any]) -> Any:
    request = urllib.request.Request(server.base_url + path, data=json.dumps(body).encode(), method=method,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - loopback only
        return json.load(response)["data"]


def figma_journey(run: Run, server: Server, page: Page, phone: Page, zernio: str, figma: str) -> None:  # noqa: C901, PLR0915
    base = server.base_url
    t = page.get_by_test_id
    ids: dict[str, str] = {}

    def shoot(name: str, path: str | None = None, *, on_phone: bool = True) -> None:
        run.shot(page, name)
        if not on_phone:
            return
        target = path or page.url.replace(base, "")
        phone.goto(base + target)
        phone.reload()
        phone.wait_for_load_state("networkidle")
        run.shot(phone, f"{name}-390")
        if overflow(phone) > 0:
            run.problems.append(f"[phone] {target}: horizontal overflow {overflow(phone)} px")
        run.visited.append(target)

    def narrow(name: str) -> None:
        """The same screen, with what was typed still on it, at phone width."""
        page.set_viewport_size(PHONE)
        run.shot(page, f"{name}-390")
        if overflow(page) > 0:
            run.problems.append(f"[phone] {name}: horizontal overflow {overflow(page)} px")
        page.set_viewport_size(DESKTOP)

    def frame(node: str) -> Any:
        return page.locator(f"[data-testid=figma-frame][data-frame-id='{node}']")

    def state(post: str) -> dict[str, Any]:
        found = api(server, f"/api/posts/{post}/publishing")["publications"]
        return next(item for item in found if item["channel"] == "linkedin")

    def set_up() -> None:
        """A239: a name, then the Calendar says to connect the page; picking it brings its posts in at once."""
        send(server, "PUT", "/api/calendar/settings", {"timezone": ZONE})
        page.goto(base + "/")
        page.wait_for_url("**/setup")
        expect(t("quickstart-build")).to_have_count(0)            # nothing about voice, colours or sources
        shoot("setup")
        t("quickstart-name").fill("Acme Robotics")
        t("quickstart-defaults").click()
        page.wait_for_url("**/calendar", timeout=30_000)
        ids["brand"] = api(server, "/api/brands")["items"][0]["id"]
        expect(t("calendar-connect")).to_be_visible()
        shoot("calendar-connect")
        t("calendar-connect-link").click()
        page.wait_for_url("**/connections")
        t("conn-posting-key").fill(ZERNIO_KEY)
        t("conn-posting-connect").click()
        select = t("conn-posting-account-linkedin")
        select.select_option(select.locator("option", has_text=ZERNIO_PAGE).get_attribute("value"))
        t("conn-posting-use-linkedin").click()
        read = t("conn-posting-read-linkedin")
        expect(read).to_have_attribute("data-state", "success", timeout=30_000)
        expect(read).to_contain_text("already out")
        shoot("connections-picked")
        t("conn-posting-calendar-linkedin").click()
        page.wait_for_url("**/calendar")
        expect(t("calendar-connect")).to_have_count(0)
        # Zernio knows only when a LinkedIn post was made: the Calendar says so and leads to LinkedIn's own export
        page.goto(base + f"/calendar?view=week&date={dt.date.today() - dt.timedelta(days=7)}")
        expect(t("calendar-unsure")).to_be_visible()
        t("calendar-fix-dates").click()
        expect(t("linkedin-export-panel")).to_be_visible()
        expect(t("property-row")).to_have_count(1)
        target = t("linkedin-export-panel").locator("select").first.input_value()
        assert target.startswith("pp_"), "the export would make a second list instead of fixing the page's own"
        expect(t("linkedin-export-waiting")).to_be_visible()      # a grey button says what it waits for
        shoot("fix-dates")
        # one post is quicker by hand
        page.goto(base + f"/calendar?view=week&date={dt.date.today() - dt.timedelta(days=7)}")
        unsure = page.locator("[data-testid=calendar-published][data-unconfirmed=true]")
        expect(unsure.first).to_be_visible()
        before = unsure.count()
        unsure.first.click()
        shown = dt.datetime.fromisoformat(t("published-date").input_value())
        t("published-date").fill((shown - dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M"))
        shoot("set-date", on_phone=False)
        narrow("set-date")
        t("published-date-save").click()
        expect(t("published-dialog")).to_have_count(0)
        expect(unsure).to_have_count(before - 1)

    def home() -> None:
        page.goto(base + "/")
        page.wait_for_url("**/calendar")
        expect(t("nav-create")).to_have_count(0)
        expect(t("lineup-scheduled")).to_contain_text("Nothing scheduled")
        for key in ("batch", "themes"):
            expect(t(f"calendar-tab-{key}")).to_have_count(0)
        expect(t("calendar-plan-week")).to_have_count(0)
        shoot("calendar-empty")

    def connect() -> None:
        t("calendar-add").click()
        page.wait_for_url("**/add")
        expect(t("figma-connect-card")).to_be_visible()
        shoot("figma-connect")
        t("figma-token").fill("figd_wrong_token_000000")
        t("figma-connect").click()
        expect(t("figma-token-error")).to_be_visible()
        run.problems[:] = [item for item in run.problems
                           if not ("status of 4" in item and "/api/figma/connection" in item)]   # asked for on purpose
        t("figma-token").fill(TOKEN)
        t("figma-connect").click()
        expect(t("figma-file-form")).to_be_visible(timeout=20_000)
        expect(t("figma-connect-card")).to_have_count(0)

    def read_file() -> None:
        t("figma-file-url").fill(FILE_URL.removeprefix("https://"))        # the way browsers copy it
        t("figma-file-add").click()
        expect(t("figma-frames")).to_be_visible(timeout=30_000)
        chosen = t("figma-page").locator("option:checked")
        expect(chosen).to_have_text("2. Social media")                  # not the first page the link names
        expect(t("figma-frame")).to_have_count(7)
        expect(frame("2:4")).to_have_count(0)                              # the 64 px icon is no post
        t("figma-show-all").click()
        expect(frame("2:4")).to_have_count(1)
        t("figma-show-all").click()
        shoot("figma-frames", "/add")

    def prepare() -> None:
        frame("2:1").click()
        frame("2:3").click()
        expect(t("figma-chosen")).to_have_text("2 chosen")
        t("figma-next").click()
        expect(t("prepare-row")).to_have_count(2)
        first, second = t("prepare-when-0").input_value(), t("prepare-when-1").input_value()
        assert first and second and first[:10] < second[:10], f"two different free days: {first}, {second}"
        assert dt.datetime.fromisoformat(first).weekday() < 5, first
        t("prepare-schedule").click()                                       # captions are missing: it says so
        expect(t("prepare-blocked")).to_have_text("2 posts are not ready yet.")
        expect(t("prepare-confirm")).to_have_count(0)
        for index, caption in enumerate(CAPTIONS):
            t(f"prepare-caption-{index}").fill(caption)
        run.shot(page, "prepare")
        narrow("prepare")

    def schedule_all() -> None:
        t("prepare-schedule").click()
        confirm = t("prepare-confirm")
        expect(confirm.get_by_test_id("prepare-confirm-row")).to_have_count(2)
        expect(confirm).to_contain_text(f"posted to {ZERNIO_PAGE} through Zernio")
        run.shot(page, "confirm")
        narrow("confirm")
        confirm.get_by_test_id("prepare-confirm-go").click()
        expect(t("prepare-finished")).to_be_visible(timeout=60_000)
        expect(t("prepare-row-done")).to_have_count(2)
        expect(t("prepare-row-error")).to_have_count(0)
        run.shot(page, "scheduled")
        held = json.load(urllib.request.urlopen(f"{zernio}/_fake/requests", timeout=10))["posts"]  # noqa: S310
        waiting = [item for item in held if item["status"] == "scheduled"]
        assert len(waiting) == 2, held
        assert sorted(item["content"] for item in waiting) == sorted(CAPTIONS), waiting
        href = t("prepare-row-open").first.get_attribute("href") or ""
        ids["first"] = href.rsplit("/", 1)[1]
        assert state(ids["first"])["handed_over"], state(ids["first"])

    def carousel() -> None:
        t("prepare-more").click()
        expect(frame("2:1")).to_have_attribute("data-added", "true")
        for node in ("2:51", "2:52", "2:53"):
            frame(node).click()
        t("figma-carousel").click()
        expect(t("prepare-row")).to_have_count(1)
        expect(t("prepare-row")).to_contain_text("Carousel, 3 slides")
        t("prepare-caption-0").fill(CAROUSEL)
        t("prepare-drafts").click()
        expect(t("prepare-row-done")).to_contain_text("Saved as a draft", timeout=60_000)
        ids["carousel"] = (t("prepare-row-open").first.get_attribute("href") or "").rsplit("/", 1)[1]

    def calendar() -> None:
        t("prepare-calendar").click()
        page.wait_for_url("**/calendar")
        expect(t("lineup-scheduled")).to_have_attribute("data-count", "2")
        expect(t("lineup-drafts")).to_have_text("1 draft")
        first = state(ids["first"])
        day = dt.datetime.fromisoformat(first["scheduled_at"].replace("Z", "+00:00")).date()
        ids["day"] = day.isoformat()
        page.goto(base + f"/calendar?view=month&date={ids['day']}")
        chip = t(f"calendar-upcoming-{first['id']}")
        expect(chip).to_be_visible()
        shoot("calendar-scheduled")
        planned = page.locator(f"[data-testid=calendar-planned][data-post-id='{ids['carousel']}']")
        when = api(server, f"/api/posts/{ids['carousel']}")["publish_at"][:10]
        page.goto(base + f"/calendar?view=week&date={when}")
        expect(planned).to_contain_text("Draft, not approved")
        shoot("calendar-planned")

    def move() -> None:
        first = state(ids["first"])
        page.goto(base + f"/calendar?view=week&date={ids['day']}")
        chip = t(f"calendar-upcoming-{first['id']}")
        expect(chip).to_be_visible()
        days = page.locator("[data-testid=calendar-day]")
        dates = [days.nth(index).get_attribute("data-date") for index in range(days.count())]
        today = dt.date.today().isoformat()
        target = next(date for date in reversed(dates) if date and date != ids["day"] and date >= today)
        chip.drag_to(page.locator(f"[data-testid=calendar-day][data-date='{target}']"))
        dialog = t("move-dialog")
        expect(dialog).to_be_visible()
        assert t("move-at").input_value()[:10] == target, t("move-at").input_value()
        run.shot(page, "move")
        narrow("move")
        t("move-go").click()
        expect(dialog).to_have_count(0, timeout=20_000)
        expect(page.locator(f"[data-testid=calendar-day][data-date='{target}']")
               .get_by_test_id(f"calendar-upcoming-{first['id']}")).to_be_visible(timeout=20_000)
        moved = state(ids["first"])
        assert moved["handed_over"] and moved["scheduled_at"][11:] == first["scheduled_at"][11:], (first, moved)
        ids["moved"] = target

    def add_on_a_day() -> None:
        day = page.locator("[data-testid=calendar-day-add]").last
        day.click()
        page.wait_for_url(re.compile(r"/add\?date="))
        date = page.url.rsplit("=", 1)[1]
        frame("2:61").click()
        t("figma-next").click()
        assert t("prepare-when-0").input_value()[:10] == date, t("prepare-when-0").input_value()
        t("prepare-back").click()
        expect(t("figma-frames")).to_be_visible()

    def latest_and_schedule() -> None:
        page.goto(base + f"/posts/{ids['carousel']}")
        expect(t("post-figma")).to_contain_text("Acme Brand Guidelines")
        for hidden in ("post-make-video", "caption-refine", "post-direction", "asset-refine"):
            expect(t(hidden)).to_have_count(0)
        before = page.locator("[data-testid=asset-image]").get_attribute("src")
        post_json(f"{figma}/_fake", {"revision": 7})
        t("post-figma-refresh").click()
        expect(page.locator("[data-testid=asset-image]")).not_to_have_attribute("src", before or "", timeout=30_000)
        shoot("post-draft", f"/posts/{ids['carousel']}")
        t("schedule-draft-next").click()
        confirm = t("schedule-draft-confirm")
        expect(confirm).to_contain_text(f"posted to {ZERNIO_PAGE} through Zernio")
        expect(confirm).to_contain_text(CAROUSEL)
        run.shot(page, "post-confirm")
        t("schedule-draft-go").click()
        expect(t("publication-handed-over")).to_be_visible(timeout=30_000)
        expect(t("schedule-draft")).to_have_count(0)
        expect(t("post-status")).to_have_attribute("data-status", "scheduled")
        shoot("post-scheduled", f"/posts/{ids['carousel']}")

    def published_then_deleted() -> None:
        hook = api(server, f"/api/posting-service?brand_id={ids['brand']}")["webhook_url"]
        done = post_json(f"{zernio}/_fake/publish-due", {"ahead_days": 30, "hook_url": hook, "secret": ZERNIO_SECRET})
        assert len(done["published"]) == 3, done
        live = state(ids["first"])
        assert live["status"] == "published" and live["url"], live
        # a post is only looked for on the page once it has been out for an hour: move this one's clock back
        with sqlite3.connect(server.workdir / "boot.sqlite3", timeout=20) as database:
            database.execute("UPDATE publication SET published_at = datetime(published_at, '-3 hours') WHERE id = ?",
                             (live["id"],))
        post_json(f"{zernio}/_fake/delete-live", {"url": live["url"]})
        page.goto(base + "/properties")
        page.locator("[data-testid=property-row][data-kind=linkedin]").get_by_test_id("property-read-service").click()
        expect(t("toast").last).to_be_visible(timeout=30_000)
        page.goto(base + f"/posts/{ids['first']}#pack")
        expect(t("publish-missing-linkedin")).to_be_visible(timeout=20_000)
        shoot("post-missing", f"/posts/{ids['first']}#pack")
        start, end = dt.date.today() - dt.timedelta(days=2), dt.date.today() + dt.timedelta(days=2)
        when = api(server, f"/api/calendar/entries?brand_id={ids['brand']}&from={start}&to={end}")["published"]
        gone = next(entry for entry in when if entry.get("post_id") == ids["first"])
        assert gone["missing"], gone
        page.goto(base + f"/calendar?view=week&date={gone['local_date']}")
        chip = page.locator(f"[data-testid=calendar-published][data-entry-id='{gone['id']}']")
        expect(chip).to_have_attribute("data-missing", "true")
        chip.click()
        expect(t("published-missing")).to_be_visible()
        expect(t("published-reuse")).to_have_count(0)
        run.shot(page, "calendar-missing")
        t("published-post").click()
        t("publish-deleted-linkedin").click()
        expect(t("post-status")).to_have_attribute("data-status", "approved", timeout=20_000)
        expect(t("publish-schedule")).to_be_visible()

    def connections() -> None:
        page.goto(base + "/connections")
        expect(t("connection-figma")).to_have_attribute("data-state", "connected")
        expect(t("connection-figma-reason")).to_contain_text(TOKEN[-4:])
        shoot("connections")
        page.goto(base + "/library")
        expect(t("library-add")).to_be_visible()
        shoot("library")

    chain(run, [("figma: a brand from defaults, posting to its LinkedIn page through Zernio", set_up),
                ("figma: home is the Calendar; nothing offers to make posts", home),
                ("figma: a wrong token is refused, the right one connects", connect),
                ("figma: the file link opens the social media page with its seven posts", read_file),
                ("figma: two posts, two free days; without captions it does not go on", prepare),
                ("figma: schedule both after one look at what goes where; Zernio holds them", schedule_all),
                ("figma: three frames as one carousel, kept as a draft", carousel),
                ("figma: the Calendar shows the line-up, both posts and the planned draft", calendar),
                ("figma: drag a post to another day; it moves at Zernio too", move),
                ("figma: + on a day starts a post on that day", add_on_a_day),
                ("figma: the latest from Figma, then approve and schedule in one step", latest_and_schedule),
                ("figma: published, deleted on LinkedIn, noticed and marked", published_then_deleted),
                ("figma: Connections and Library", connections)])


def run_figma(out: Path) -> int:
    run = Run(out)
    expect.set_options(timeout=15_000)
    print(f"ui_smoke: journey figma; screenshots in {out}", flush=True)
    zernio_process, zernio_port = start_fake()
    figma_process, figma_port = start_fake("fake_figma_posts", "/openapi.json")
    try:
        env = {**NO_ZERNIO, "CONTENT0_LOG_LEVEL": "INFO", "CONTENT0_CREATE_ENABLED": "false",
               "CONTENT0_PUBLISHER": "zernio", "CONTENT0_PERFORMANCE_SOURCE": "zernio",
               "CONTENT0_ZERNIO_API_BASE": f"http://127.0.0.1:{zernio_port}/api/v1",
               "CONTENT0_ZERNIO_WEBHOOK_SECRET": ZERNIO_SECRET,
               "CONTENT0_FIGMA_API_BASE": f"http://127.0.0.1:{figma_port}/v1"}
        with running_server(env) as server, sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                context = browser.new_context(viewport=DESKTOP, timezone_id=ZONE)
                page, phone = context.new_page(), context.new_page()
                phone.set_viewport_size(PHONE)
                run.watch(page, "desktop")
                run.watch(phone, "phone")
                try:
                    figma_journey(run, server, page, phone, f"http://127.0.0.1:{zernio_port}",
                                  f"http://127.0.0.1:{figma_port}")
                except Exception as error:  # noqa: BLE001 - reported below; the run fails
                    run.problems.append(f"THE JOURNEY STOPPED: {str(error)[:800]}")
                if run.problems:
                    run.shot(page, "stopped-here")
                context.close()
            finally:
                browser.close()
            return finish(run, out, server)
    finally:
        stop(zernio_process)
        stop(figma_process)
