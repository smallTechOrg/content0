"""The whole Phase 1 journey in a real browser, with the real LLM.

    uv run python tests/e2e/ui_smoke.py [screenshot_dir]

Starts its own server (``uv run content0 serve``) on a free port with a throwaway database and file directory,
so it never touches real data, and drives the installed Chrome through:

  wizard (name; upload the guidelines; paste a source; add a Google Doc link and see "Needs a Zer0
  connection"; extract with live steps; edit one profile field; see the palette; attach the bundled font;
  upload both logos; render a preview; save) -> brand page shows version 1 -> create an image post for
  LinkedIn and X (numbers and an ``<img onerror>`` payload in the topic, a mode, an angle) -> live steps ->
  captions, image options, a size tab per size, every check passed -> edit a caption -> refine one
  ("shorter") -> change the mode in the spec editor and re-render -> history -> the locked pack -> submit ->
  approve -> the pack (captions, copy to the clipboard, every file, the archive, the "Mark as published"
  stub) -> library and its status filter -> a carousel (slides, PDF) -> a video (duration, GIF) -> the five
  stub pages -> every visited page again at 390 px.

``--journey zernio`` posts through the posting service against the fake Zernio (``tests/fakes/fake_zernio.py``,
served on its own port; the real zernio.com is never called and no LLM is needed): paste the key -> pick the
LinkedIn page -> upload and approve a post -> schedule it with the confirm step -> it is handed to Zernio and on
the Calendar -> the fake publishes it and fires a signed webhook -> the post shows the live link -> Properties:
"Read from Zernio" lists the page's posts with their numbers.

``--journey figma`` is the way the product is used now (A235), against the fake Figma and the fake Zernio, with
making posts switched off: paste a Figma token -> paste the file link -> choose posts -> captions and days -> schedule
them all -> a carousel as a draft -> the Calendar's line-up, moving a post to another day -> the latest from Figma ->
approve and schedule -> published -> deleted on LinkedIn, noticed and marked.

``--journey quickstart`` drives the quick start instead: pasted text -> "Build my brand" -> the review screen ->
Save -> an image post; then "Start with defaults". ``--journey all`` runs phase1, phase2 and then quickstart.

Exits non-zero on any JS console error, page error, ``dialog`` event, failed step, or horizontal overflow at
390 px. Screenshots go to the directory given as the first argument (a temporary one by default). Needs
``CONTENT0_LLM_*`` in ``.env``, a built ``frontend/dist``, Google Chrome, and ffmpeg for the video step.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import re
import sys
import tempfile
import time
import traceback
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from playwright.sync_api import Page, expect, sync_playwright  # noqa: E402

from scripts.boot_check import Server, free_port, running_server, stop  # noqa: E402

FIXTURES = REPO_ROOT / "tests" / "fixtures" / "smalltech"
GUIDELINES = FIXTURES / "guidelines.md"
LOGOS = {"light": FIXTURES / "logo-smalltech.svg", "dark": FIXTURES / "logo-smalltech-reversed.svg"}

EXTRACT_TIMEOUT_MS = 600_000        # a real extraction takes about a minute
PRODUCE_TIMEOUT_MS = 600_000        # a real image post takes about half a minute; a carousel longer
VIDEO_TIMEOUT_MS = 900_000
PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 900}

BRAND_NAME = "Smoke brand"
XSS = '<img src=x onerror="window.__xss=1">'
TOPIC = ("68% of enterprises moved at least one AI pilot into production in 2026, up from 41% in 2025. "
         f"{XSS} The teams that got there started with one workflow and measured it before and after.")
CAROUSEL_TOPIC = ("What our survey says about AI in engineering teams in 2026: 68% of enterprises moved at least one "
                  "AI pilot into production. 62% of teams use AI for code review, 41% for testing and 19% for incident "
                  "response. The teams that shipped picked one workflow, measured the baseline and shipped to a small "
                  "group first.")
VIDEO_TOPIC = ("68% of enterprises moved at least one AI pilot into production in 2026. The hard part is not the "
               "model, it is the workflow around it.")
PASTED = ("Company facts. We run a yearly survey called State of AI. The 2026 edition covered 420 enterprises. "
          "Our workshops run for two days and take at most 12 people.")
# Phase 4 replaced the last stub (Performance).

# Phase 2
JOURNEYS = ("phase1", "phase2", "quickstart", "phase3", "phase4", "zernio", "figma", "all")
ZONE = "Europe/Berlin"              # the browser's zone; "Use my time zone" takes it
CADENCE = [("linkedin", 1, "09:00"), ("linkedin", 3, "09:00"), *[("x", day, "12:30") for day in range(7)]]
THEME = "Pilots that reach production"
IDEAS = [("How a two-day workshop turns one workflow into a measured AI pilot", True),
         ("Three numbers from State of AI 2026 that surprised our clients", False)]
REWRITE = "Why the baseline weeks decide whether an AI pilot reaches production"
ANGLE = "Open with the 68% figure, then name the one step most teams skip"
COMMENT = "Smoke run: can this caption name the survey in its first line?"
CHANGES = "Smoke run: please lead with the number and cut the last sentence."
HISTORY = REPO_ROOT / "tests" / "fixtures" / "e2e" / "linkedin_history.txt"
PROPOSE_TIMEOUT_MS = 600_000        # one batched model call for the week
BATCH_PRODUCE_TIMEOUT_MS = 1_500_000    # two real posts, one after the other
REPURPOSE_TIMEOUT_MS = 300_000

# Phase 2, slice J: the quick start
QUICK_BRAND = "Harbor and Pine"
QUICK_TEXT = ("Harbor and Pine is a small studio that helps independent outdoor gear brands write and design for "
              "social media. We sound calm, practical and warm, and we never hype. Our audience is marketing leads at "
              "independent outdoor companies. Our colours: Pine #1F4D3A for headlines and dark grounds, Sand #F4EFE6 "
              "for light grounds, Ember #D9822B as the single highlight. We use Lora for headlines and Source Sans 3 "
              "for body text.")
QUICK_TOPIC = ("In our 2026 survey of 120 outdoor brands, 64% said short how-to posts beat product shots. Lead with "
               "the number and say what to try next week.")
DEFAULTS_BRAND = "Defaults brand"
# Phase 3 (P3-A, P3-B)
P3_BRAND = "Motion brand"
P3_TOPIC = ("In our 2026 survey of 420 enterprises, 68% moved at least one AI pilot into production, up from 41% in "
            "2025. Lead with the number.")
P3_IDEA = ("68% of enterprises moved an AI pilot into production in 2026, up from 41%. Show the number building up "
           "as a row of pilots that light up one by one.")
ANIMATION_TIMEOUT_MS = 900_000
# Brand settings (P3-A): one section per screen
BRAND_SECTIONS = ("import", "voice", "colours", "fonts", "logos", "layout", "rules", "motion", "versions", "notes")


class Run:
    """What happened: the steps that passed, and everything that must never happen."""

    def __init__(self, out: Path) -> None:
        self.out = out
        self.problems: list[str] = []
        self.steps: list[str] = []
        self.not_run: list[str] = []
        self.visited: list[str] = []
        self.shots = 0

    def watch(self, page: Page, tag: str) -> None:
        def console(message: Any) -> None:
            if message.type == "error":
                url = (message.location or {}).get("url", "")
                self.problems.append(f"[{tag}] console error: {message.text} ({url})")

        def dialog(found: Any) -> None:
            self.problems.append(f"[{tag}] blocking dialog: {found.type} {found.message}")
            found.dismiss()

        page.on("console", console)
        page.on("pageerror", lambda error: self.problems.append(f"[{tag}] page error: {error}"))
        page.on("dialog", dialog)

    def shot(self, page: Page, name: str) -> None:
        self.shots += 1
        page.wait_for_timeout(300)
        page.screenshot(path=str(self.out / f"{self.shots:02d}-{name}.png"), full_page=True)

    def step(self, name: str, action: Callable[[], None]) -> bool:
        started = time.time()
        try:
            action()
        except Exception as error:  # noqa: BLE001 - a failed step is reported and fails the run
            detail = str(error).strip().splitlines()
            self.problems.append(f"FAILED STEP \"{name}\": {' | '.join(detail[:12])[:1500]}")
            print(f"  FAILED  {name}\n{traceback.format_exc(limit=3)}", flush=True)
            return False
        self.steps.append(name)
        print(f"  ok      {name} ({time.time() - started:.0f} s)", flush=True)
        return True

    def skip(self, name: str, why: str) -> None:
        self.not_run.append(f"{name}: {why}")
        print(f"  NOT RUN {name}: {why}", flush=True)


def overflow(page: Page) -> int:
    return int(page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth"))


def api(server: Server, path: str) -> Any:
    with urllib.request.urlopen(server.base_url + path, timeout=30) as response:  # noqa: S310 - loopback only
        return json.load(response)["data"]


def fetch(page: Page, server: Server, href: str) -> tuple[int, bytes]:
    url = href if href.startswith("http") else server.base_url + href
    response = page.request.get(url)
    return response.status, response.body()


def open_more_options(page: Page) -> None:
    """The create screen keeps channels and the rest of the direction under "More options" (P3-A)."""
    panel = page.get_by_test_id("direction-panel")
    if panel.get_attribute("open") is None:
        panel.locator("summary").click()


def pick_format(page: Page, fmt: str) -> None:
    """Format chips are labels around a visually hidden radio (P3-A): click the chip."""
    page.get_by_test_id(f"format-{fmt}").locator("xpath=..").click()
    expect(page.get_by_test_id(f"format-{fmt}")).to_be_checked()


def wait_for_run(page: Page, timeout_ms: int) -> None:
    """The post page while a job runs: live steps, then the page is editable again and nothing failed."""
    t = page.get_by_test_id
    expect(t("post-page")).to_have_attribute("data-working", "false", timeout=timeout_ms)
    if t("run-failed").count():
        raise AssertionError("the run failed: " + t("run-failed").inner_text().replace("\n", " | ")[:600])


def revision_of(page: Page) -> int:
    return int(re.sub(r"\D", "", page.get_by_test_id("post-revision").inner_text()))


def wait_for_revision(page: Page, after: int, timeout_ms: int) -> None:
    expect(page.get_by_test_id("post-revision")).not_to_have_text(f"Revision {after}", timeout=timeout_ms)
    wait_for_run(page, timeout_ms)


def set_up_brand(run: Run, server: Server, page: Page, ids: dict[str, str]) -> None:  # noqa: PLR0915
    """The wizard, from "/" with no brand to a saved brand (version 1); its id goes into ``ids["brand"]``."""
    base = server.base_url
    t = page.get_by_test_id

    # ---------------------------------------------------------------- the wizard
    def name_the_brand() -> None:
        page.goto(base + "/")
        page.wait_for_url("**/setup")                       # no brand yet: "/" opens the quick start
        expect(t("dev-mode-badge")).to_contain_text("Developer mode")
        expect(t("llm-banner")).to_have_count(0)            # the gateway is configured
        expect(t("quickstart")).to_be_visible()
        t("setup-advanced").click()                         # the 7-step wizard is behind "Advanced setup"
        page.wait_for_url("**/setup?advanced=1")
        expect(t("wizard-step-1")).to_have_attribute("data-current", "true")
        run.shot(page, "wizard-name")
        t("brand-name").fill(BRAND_NAME)
        t("brand-create").click()
        page.wait_for_url(re.compile(r"/setup/br_"))
        ids["brand"] = page.url.rstrip("/").rsplit("/", 1)[1]
        expect(t("wizard-step-2")).to_have_attribute("data-current", "true")

    def add_sources() -> None:
        expect(t("sources-next")).to_be_disabled()
        t("source-tab-upload").click()
        t("source-upload-input").set_input_files(str(GUIDELINES))
        expect(t("source-item")).to_have_count(1)
        expect(t("source-item").first).to_have_attribute("data-status", "ready")
        t("source-tab-paste").click()
        t("source-paste-title").fill("Company facts")
        t("source-paste-text").fill(PASTED)
        t("source-paste-add").click()
        expect(t("source-item")).to_have_count(2)
        t("source-tab-gdoc").click()
        t("source-gdoc-input").fill("https://docs.google.com/document/d/11j_ROiltzQbYayiB2hGxQQUl7coqa/edit")
        t("source-gdoc-add").click()
        expect(t("source-item")).to_have_count(3)
        expect(t("source-needs-connection")).to_have_count(1)
        expect(t("source-needs-connection")).to_have_text("Needs a Zer0 connection")
        expect(t("sources-next")).to_be_enabled()           # a source that needs a connection blocks nothing
        run.shot(page, "wizard-sources")
        t("sources-next").click()
        expect(t("wizard-step-3")).to_have_attribute("data-current", "true")

    def extract() -> None:
        t("extract-start").click()
        expect(t("step-progress")).to_be_visible(timeout=20_000)
        expect(t("step-gather")).to_be_visible()
        run.shot(page, "wizard-extract-running")
        page.wait_for_selector("[data-testid=extract-done], [data-testid=extract-error]", timeout=EXTRACT_TIMEOUT_MS)
        if t("extract-error").count():
            raise AssertionError("extraction failed: " + t("extract-error").first.inner_text()[:600])
        for key in ("gather", "profile", "tokens", "rules", "validate"):
            expect(t(f"step-{key}")).to_have_attribute("data-status", "done")
        expect(t("skipped-source")).to_have_count(1)        # the Google Doc, with the reason
        expect(t("skipped-source")).to_contain_text("Needs a Zer0 connection")
        run.shot(page, "wizard-extract-done")
        t("extract-next").first.click()
        expect(t("wizard-step-4")).to_have_attribute("data-current", "true")

    def edit_the_profile() -> None:
        summary = t("profile-summary")
        expect(summary).not_to_have_value("")
        summary.fill("Applied AI consulting, training and advisory for teams that want working systems.")
        chip = t("profile-group-summary").get_by_test_id("provenance-chip")
        expect(chip).to_contain_text("Edited")
        expect(chip).to_have_attribute("data-status", "manual")
        run.shot(page, "wizard-profile")
        t("wizard-next").click()
        expect(t("wizard-step-5")).to_have_attribute("data-current", "true")

    def see_the_palette() -> None:
        expect(t("design-issues")).to_have_attribute("data-pending", "false", timeout=20_000)
        assert t("palette-row").count() >= 6, f"{t('palette-row').count()} palette rows"
        hexes = [value.upper() for value in t("palette-row").get_by_test_id("palette-hex").evaluate_all(
            "nodes => nodes.map(node => node.value)")]
        for listed in ("#C9903C", "#23201D", "#F5F4F0"):
            assert listed in hexes, f"{listed} is not in the palette shown: {hexes}"
        run.shot(page, "wizard-design")
        t("wizard-next").click()
        expect(t("wizard-step-6")).to_have_attribute("data-current", "true")

    def fonts_and_logos() -> None:
        family = t("font-family").first
        expect(family).to_have_attribute("data-family", "Montserrat")
        if family.get_attribute("data-state") == "missing":
            t("font-bundled-add").first.click()             # the bundled family of that name is preselected
        expect(family).to_have_attribute("data-state", "bundled", timeout=20_000)
        expect(t("font-state").first).to_have_text("Bundled font attached")
        for ground, path in LOGOS.items():
            t(f"logo-{ground}-input").set_input_files(str(path))
            expect(t(f"logo-{ground}-image")).to_be_visible(timeout=20_000)
            expect(t(f"logo-{ground}")).to_have_attribute("data-state", "present")
        page.wait_for_function(
            "Array.from(document.querySelectorAll('[data-testid$=-image]'))"
            ".every(i => i.complete && i.naturalWidth > 0)")
        run.shot(page, "wizard-fonts-logos")

    def render_a_preview() -> None:
        t("wizard-step-5").click()
        expect(t("design-issues")).to_have_attribute("data-pending", "false", timeout=20_000)
        expect(t("design-issues")).to_have_attribute("data-errors", "0", timeout=20_000)
        t("preview-render").click()
        page.wait_for_selector("[data-testid=preview-image], [data-testid=preview-error]", timeout=90_000)
        if t("preview-error").count():
            raise AssertionError("the preview failed: " + t("preview-error").inner_text()[:400])
        page.wait_for_function("(() => { const i = document.querySelector('[data-testid=preview-image]');"
                               " return i && i.complete && i.naturalWidth > 0; })()")
        preview = t("design-preview")
        assert preview.locator("[data-testid^=preflight-rule-]").count() >= 15
        assert preview.locator("[data-testid^=preflight-rule-][data-status=fail]").count() == 0, \
            preview.get_by_test_id("preflight-list").inner_text()[:800]
        run.shot(page, "wizard-preview")

    def save_the_brand() -> None:
        t("wizard-step-7").click()
        expect(t("readiness-list")).to_have_attribute("data-ready", "false", timeout=20_000)   # no version yet
        expect(t("readiness-fonts")).to_have_attribute("data-state", "ok")
        expect(t("readiness-logos")).to_have_attribute("data-state", "ok")
        expect(t("readiness-issues")).to_have_attribute("data-state", "ok")
        run.shot(page, "wizard-save")
        t("brand-save").click()
        expect(t("toast").filter(has_text="Brand saved")).to_be_visible(timeout=30_000)
        page.wait_for_url(f"**/brands/{ids['brand']}")
        expect(t("brand-version")).to_have_text("Version 1")
        expect(t("brand-readiness")).to_have_text("Ready for posts")
        for tab in BRAND_SECTIONS:
            t(f"brand-tab-{tab}").click()
            page.wait_for_timeout(300)
        run.shot(page, "brand-page")
        run.visited.append(f"/brands/{ids['brand']}")

    for name, action in (("wizard: name the brand", name_the_brand),
                         ("wizard: upload, paste, Google Doc", add_sources),
                         ("wizard: extract with live steps", extract),
                         ("wizard: edit a profile field", edit_the_profile),
                         ("wizard: see the palette", see_the_palette),
                         ("wizard: attach the bundled font, upload both logos", fonts_and_logos),
                         ("wizard: render a preview", render_a_preview),
                         ("wizard: save; the brand page shows version 1", save_the_brand)):
        if not run.step(name, action):
            raise RuntimeError("the brand could not be set up; the rest of the journey needs it")


def journey(run: Run, server: Server, page: Page) -> dict[str, str]:  # noqa: C901, PLR0915 - one long story
    """Phase 1: the wizard, an image post through approval and its pack, the library, a carousel, a video and
    the stub pages."""
    t = page.get_by_test_id
    ids: dict[str, str] = {}
    set_up_brand(run, server, page, ids)

    design = api(server, f"/api/brands/{ids['brand']}")["design_system"]
    options_wanted = 2 if int(design["process"]["design_options"]) >= 2 else 1

    # ---------------------------------------------------------------- an image post
    def create(topic: str, fmt: str, channels: list[str], mode: str, **extra: str) -> str:
        t("nav-create").first.click()
        page.wait_for_url("**/create")
        expect(t("create-form")).to_be_visible()
        t("create-topic").fill(topic)
        pick_format(page, fmt)
        open_more_options(page)
        for channel in ("linkedin", "x", "instagram"):
            t(f"channel-{channel}").set_checked(channel in channels)
        t(f"direction-mode-{mode}").check()
        t("direction-series").fill("State of AI 2026")
        t("direction-source").fill("State of AI 2026 survey")
        t("direction-basis").fill("420 enterprises")
        for field, value in extra.items():
            t(field).fill(value)
        if "/create" not in run.visited:
            run.visited.append("/create")
            run.shot(page, "create-form")
        t("create-submit").click()
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=30_000)
        return page.url.rstrip("/").rsplit("/", 1)[1]

    def create_the_image_post() -> None:
        ids["image"] = create(TOPIC, "image", ["linkedin", "x"], "dark",
                              **{"direction-angle": "Lead with the number, then say what the teams did."})
        expect(t("step-progress")).to_be_visible(timeout=20_000)
        for key in ("context", "plan", "draft", "review", "design", "render", "preflight", "save"):
            expect(t(f"step-{key}")).to_be_visible()
        expect(t("step-motion")).to_have_count(0)
        run.shot(page, "post-running")
        wait_for_run(page, PRODUCE_TIMEOUT_MS)
        run.visited.append(f"/posts/{ids['image']}")

    def read_the_image_post() -> None:
        expect(t("post-status")).to_have_attribute("data-status", "draft")
        for channel in ("linkedin", "x"):
            body = t(f"caption-{channel}").get_by_test_id("caption-body")
            expect(body).to_be_visible()
            assert len(body.inner_text().strip()) > 20, f"the {channel} caption is empty"
        expect(t("caption-instagram")).to_have_count(0)
        # the payload in the topic is text everywhere: nothing ran, no element was made from it
        assert page.evaluate("window.__xss") is None, "the <img onerror> payload ran"
        assert page.locator("img[src='x']").count() == 0, "the payload became an element"
        # what the brand's own data asks for (process.design_options), no more and no fewer
        expect(page.locator("[data-testid^=asset-option-]")).to_have_count(options_wanted if options_wanted > 1 else 0)
        detail = api(server, f"/api/posts/{ids['image']}")
        assert len(detail["assets"]) == options_wanted, f"{len(detail['assets'])} options, the brand asks for " \
                                                        f"{options_wanted}"
        selected = next(asset for asset in detail["assets"] if asset["selected"])
        sizes = [rendition["size_key"] for rendition in selected["renditions"]]
        assert len(sizes) == 2, sizes                       # LinkedIn portrait and X
        for rendition in selected["renditions"]:
            t(f"rendition-{rendition['size_key']}").click()     # a size tab per size
            expect(t("rendition-info")).to_contain_text(f"{rendition['width']} × {rendition['height']}")
            page.wait_for_function(
                "(w) => { const i = document.querySelector('[data-testid=asset-image]');"
                " return i && i.complete && i.naturalWidth === w; }", arg=rendition["width"])
            rows = t("asset-panel").locator("[data-testid^=preflight-rule-]")
            assert rows.count() >= 15, f"{rows.count()} check rows"
            statuses = rows.evaluate_all("nodes => nodes.map(n => n.dataset.testid.replace('preflight-rule-', '') + "
                                         "'=' + n.dataset.status)")
            bad = [status for status in statuses if not status.endswith(("=pass", "=skipped"))]
            assert not bad, f"checks not passed at {rendition['size_key']}: {bad}"     # every rule passed
            expect(t("asset-panel").get_by_test_id("preflight-summary")).to_have_text("All checks passed")
        expect(t("asset-status")).to_have_attribute("data-status", "ready")
        expect(t("design-note")).to_be_visible()
        expect(t("post-plan")).to_be_visible()
        run.shot(page, "post-image")

    def edit_a_caption() -> None:
        before = revision_of(page)
        caption = t("caption-linkedin")
        caption.get_by_test_id("caption-edit").click()
        text = "Edited by hand for the smoke run: 68% of enterprises now have an AI pilot in production. #StateOfAI"
        caption.get_by_test_id("caption-text").fill(text)
        caption.get_by_test_id("caption-save").click()
        expect(caption.get_by_test_id("caption-body")).to_have_text(text, timeout=20_000)
        expect(t("post-revision")).to_have_text(f"Revision {before + 1}")

    def refine_a_caption() -> None:
        before = revision_of(page)
        caption = t("caption-x")
        old = caption.get_by_test_id("caption-body").inner_text()
        caption.get_by_test_id("caption-refine").click()
        caption.get_by_test_id("refine-quick-shorter").click()
        wait_for_revision(page, before, PRODUCE_TIMEOUT_MS)
        new = t("caption-x").get_by_test_id("caption-body").inner_text()
        assert new.strip() and new != old, "the refine did not change the caption"
        assert len(new) <= len(old), f"\"shorter\" made it longer ({len(old)} -> {len(new)} characters)"

    def change_the_mode() -> None:
        before = revision_of(page)
        expect(t("asset-mode")).to_have_text("Mode: Dark")
        t("asset-edit").click()
        expect(t("asset-edit-form")).to_be_visible()
        t("spec-mode").select_option("light")
        expect(t("asset-edit-check-state")).to_have_attribute("data-checking", "false", timeout=20_000)
        t("asset-save").click()
        wait_for_revision(page, before, PRODUCE_TIMEOUT_MS)
        expect(t("asset-mode")).to_have_text("Mode: Light")
        expect(t("asset-status")).to_have_attribute("data-status", "ready")
        run.shot(page, "post-light-mode")

    def see_the_history() -> None:
        current = revision_of(page)
        assert current >= 4, f"revision {current}: expected generated, edit, refine and re-render"
        expect(t("revision-item")).to_have_count(current)
        t("revision-item").last.get_by_test_id("revision-view").click()
        expect(t("revision-detail")).to_be_visible()
        expect(t("revision-caption").first).to_be_visible()
        run.shot(page, "post-history")

    def approve_and_use_the_pack() -> None:
        expect(t("pack-locked")).to_have_text("Approve this post to get its ready-to-post pack.")
        t("post-submit").click()
        expect(t("post-status")).to_have_attribute("data-status", "in_review", timeout=20_000)
        expect(t("pack-locked")).to_be_visible()
        t("post-approve").click()
        if t("approve-override-reason").count():
            raise AssertionError("approval asked for an override: a check failed on the selected visual")
        expect(t("post-status")).to_have_attribute("data-status", "approved", timeout=20_000)
        for channel in ("linkedin", "x"):
            block = t(f"pack-channel-{channel}")
            expect(block).to_be_visible(timeout=20_000)
            shown = t(f"caption-{channel}").get_by_test_id("caption-body").inner_text()
            expect(block.get_by_test_id("pack-caption")).to_have_text(shown)     # exactly the caption above it
            block.get_by_test_id("pack-copy-caption").click()
            expect(t("toast").filter(has_text="Caption copied").last).to_be_visible()
            copied = page.evaluate("navigator.clipboard.readText()")
            caption = api(server, f"/api/posts/{ids['image']}/pack")["channels"]
            wanted = next(item["caption"] for item in caption if item["channel"] == channel)
            assert copied == wanted, f"the clipboard holds {copied[:80]!r}, the {channel} caption is {wanted[:80]!r}"
            assert block.get_by_test_id("pack-file").count() == 1
            for href in block.get_by_test_id("pack-file-download").evaluate_all("nodes => nodes.map(n => n.href)"):
                assert "download=1" in href
                status, body = fetch(page, server, href)
                assert status == 200 and len(body) > 1000 and body[:4] == b"\x89PNG", (href, status, len(body))
            status, body = fetch(page, server, block.get_by_test_id("pack-download-zip").get_attribute("href") or "")
            assert status == 200 and zipfile.ZipFile(io.BytesIO(body)).namelist(), "the channel archive is empty"
        expect(t("copy-fallback")).to_have_count(0)
        status, body = fetch(page, server, t("pack-download-all").get_attribute("href") or "")
        assert status == 200, f"the whole pack answered {status}"
        names = zipfile.ZipFile(io.BytesIO(body)).namelist()
        assert {"linkedin/caption.txt", "x/caption.txt"} <= set(names), names
        for channel in ("linkedin", "x"):
            pngs = [name for name in names if name.startswith(f"{channel}/") and name.endswith(".png")]
            assert len(pngs) == 1, f"{channel}: {pngs}"
        for channel in ("linkedin", "x"):                    # Phase 4: "Mark as published" replaced the stub
            expect(t(f"publish-row-{channel}")).to_be_visible()
            expect(t(f"publish-mark-{channel}")).to_be_disabled()   # needs the live link first
        expect(t("publish-publisher-state")).to_contain_text("Post it yourself")
        run.shot(page, "post-approved-pack")

    def library() -> None:
        t("nav-library").first.click()
        page.wait_for_url("**/library*")
        card = page.locator(f"[data-testid=post-card][data-post-id={ids['image']}]")
        expect(card).to_have_attribute("data-status", "approved")
        t("filter-status").select_option("approved")
        expect(t("post-card")).to_have_count(1)
        t("filter-status").select_option("draft")
        expect(page.locator(f"[data-testid=post-card][data-post-id={ids['image']}]")).to_have_count(0)
        t("filter-status").select_option("approved")
        expect(t("post-card")).to_have_count(1)
        run.shot(page, "library")
        t("filter-status").select_option("")
        run.visited.append("/library")

    image_made = run.step("create an image post for LinkedIn and X; live steps to the end", create_the_image_post)
    if image_made:
        run.step("captions, image options, a size tab per size, every check passed; the payload is text",
                 read_the_image_post)
        run.step("edit a caption", edit_a_caption)
        run.step("refine a caption (\"shorter\")", refine_a_caption)
        run.step("change the mode in the spec editor and re-render", change_the_mode)
        run.step("history shows the revisions", see_the_history)
        if run.step("locked pack, submit, approve, the pack: captions, clipboard, files, archive, stub",
                    approve_and_use_the_pack):
            run.step("library shows the post as approved; the status filter works", library)
        else:
            run.skip("library shows the post as approved", "the post was not approved")
    else:
        for name in ("read the image post", "edit a caption", "refine a caption", "change the mode", "history",
                     "approve and the pack", "library"):
            run.skip(name, "the image post was not produced")

    # ---------------------------------------------------------------- a carousel and a video
    def carousel() -> None:
        ids["carousel"] = create(CAROUSEL_TOPIC, "carousel", ["linkedin"], "light", **{"direction-slides": "4"})
        expect(t("step-progress")).to_be_visible(timeout=20_000)
        wait_for_run(page, PRODUCE_TIMEOUT_MS)
        run.visited.append(f"/posts/{ids['carousel']}")
        thumbs = t("slide-strip").locator("[data-testid^=slide-]")
        expect(thumbs).to_have_count(4)
        thumbs.nth(2).click()
        page.wait_for_function("(() => { const i = document.querySelector('[data-testid=asset-image]');"
                               " return i && i.complete && i.naturalWidth === 1080; })()")
        status, body = fetch(page, server, t("asset-download-pdf").get_attribute("href") or "")
        assert status == 200 and body[:5] == b"%PDF-", f"the PDF link answered {status}"
        assert t("asset-status").get_attribute("data-status") in ("ready", "flagged")
        run.shot(page, "post-carousel")

    def video() -> None:
        ids["video"] = create(VIDEO_TOPIC, "video", ["linkedin"], "dark", **{"direction-duration": "8"})
        expect(t("step-progress")).to_be_visible(timeout=20_000)
        expect(t("step-motion")).to_be_visible()
        wait_for_run(page, VIDEO_TIMEOUT_MS)
        run.visited.append(f"/posts/{ids['video']}")
        expect(t("asset-video")).to_be_visible()
        page.wait_for_function("(() => { const v = document.querySelector('[data-testid=asset-video]');"
                               " if (v && v.readyState < 1) v.load(); return v && v.duration > 0; })()", timeout=60_000)
        duration = page.evaluate("document.querySelector('[data-testid=asset-video]').duration")
        assert duration > 0, "the player has no duration"
        status, body = fetch(page, server, t("asset-download-gif").get_attribute("href") or "")
        assert status == 200 and body[:4] == b"GIF8", f"the GIF link answered {status}"
        assert t("scene-strip").locator("[data-testid^=scene-]").count() >= 1
        run.shot(page, "post-video")

    run.step("create a carousel: slides visible, PDF link", carousel)
    if api(server, "/api/session")["capabilities"]["video"]["available"]:
        run.step("create a video: the player has a duration, GIF link", video)
    else:
        run.problems.append("video is not available on this machine (ffmpeg): the video step cannot run")
        run.skip("create a video", "ffmpeg is not available")

    # ---------------------------------------------------------------- the stubs
    run.step("the stub pages show their labels; Connections lists no network", lambda: stub_pages(run, page))
    return ids


def stub_pages(run: Run, page: Page, record: bool = True) -> None:
    """Performance (Phase 4) explains how to add numbers; Connections is a real page (P3-C) that lists no social
    network and says no publisher is connected. Both sit under "More" in the navigation (P3-A)."""
    t = page.get_by_test_id
    sidebar = t("sidebar")

    def open_more(key: str) -> None:
        if sidebar.get_by_test_id("nav-more-items").count() == 0:
            sidebar.get_by_test_id("nav-more").click()
        sidebar.get_by_test_id(f"nav-{key}").click()

    open_more("performance")
    expect(page.get_by_role("heading", name="Performance")).to_be_visible()
    page.wait_for_selector("[data-testid=perf-empty], [data-testid^=perf-channel-]", timeout=20_000)
    assert page.locator("text=Coming in phase").count() == 0
    open_more("connections")
    expect(t("connections-page")).to_be_visible()
    if record:
        run.visited.extend(["/performance", "/connections"])
    expect(t("connection-google")).to_contain_text("Not connected")
    expect(t("connection-figma")).to_contain_text("Not connected")
    listed = t("connections-list").inner_text().lower()
    assert not any(network in listed for network in ("linkedin", "instagram", "twitter")), listed
    expect(t("publisher-line")).to_contain_text("Publisher: none connected")
    run.shot(page, "stub-connections")

# ==================================================================== Phase 2

def chain(run: Run, steps: list[tuple[str, Callable[[], None]]]) -> bool:
    """Run steps in order; once one fails, the ones after it (which need it) are listed as not run."""
    for index, (name, action) in enumerate(steps):
        if not run.step(name, action):
            for later, _ in steps[index + 1:]:
                run.skip(later, f"\"{name}\" failed")
            return False
    return True


def phase2_journey(run: Run, server: Server, page: Page, ids: dict[str, str]) -> None:  # noqa: C901, PLR0915
    """Phase 2 on the brand in ``ids["brand"]``: calendar, backlog, weekly batch, review, properties, notes."""
    base = server.base_url
    t = page.get_by_test_id
    brand = ids["brand"]
    batch: dict[str, Any] = {}
    chosen: dict[str, dict[str, Any]] = {}

    def calendar(query: str = "") -> None:
        page.goto(f"{base}/calendar{query}")
        expect(t("calendar-page")).to_be_visible()
        expect(t("calendar-timezone")).to_be_visible(timeout=20_000)
        expect(t("calendar-brand")).to_have_value(brand)

    def item_row(item: dict[str, Any]) -> Any:
        return page.locator(f"[data-testid=batch-slot][data-item-id='{item['id']}']")

    # ---------------------------------------------------------------- calendar set-up
    def time_zone() -> None:
        calendar()
        expect(t("tz-prompt")).to_be_visible()             # first use: no zone yet
        t("tz-use-browser").click()
        expect(t("calendar-timezone")).to_have_text(f"Time zone: {ZONE}", timeout=20_000)
        expect(t("tz-prompt")).to_have_count(0)
        # the weekly run stays off so "Propose next week" makes the only batch of the run (A127)
        t("calendar-tab-settings").click()
        expect(t("settings-timezone")).to_have_value(ZONE)
        t("settings-run-enabled").set_checked(False)
        t("settings-save").click()
        expect(t("toast").filter(has_text="Calendar settings saved").last).to_be_visible()
        settings = api(server, "/api/calendar/settings")
        assert settings["timezone"] == ZONE and settings["weekly_run"]["enabled"] is False, settings

    def cadence() -> None:
        t("calendar-tab-cadence").click()
        expect(t("cadence-panel")).to_be_visible()
        for channel, weekday, at in CADENCE:
            t("cadence-add").click()
            form = t("cadence-form")
            form.get_by_test_id("cadence-channel").select_option(channel)
            form.get_by_test_id("cadence-weekday").select_option(str(weekday))
            form.get_by_test_id("cadence-time").fill(at)
            form.get_by_test_id("cadence-save").click()
            expect(t("cadence-form")).to_have_count(0)
        expect(t("cadence-row")).to_have_count(len(CADENCE))
        rules = api(server, f"/api/calendar/cadence?brand_id={brand}")["items"]
        assert sorted((rule["channel"], rule["weekday"], rule["time"]) for rule in rules) == sorted(CADENCE), rules
        run.shot(page, "p2-cadence")

    def theme() -> None:
        t("calendar-tab-themes").click()
        t("theme-add").click()
        today = dt.date.today()
        t("theme-name").fill(THEME)
        t("theme-starts").fill(today.isoformat())
        t("theme-ends").fill((today + dt.timedelta(days=30)).isoformat())
        t("theme-notes").fill("Stories of teams that took one workflow from pilot to production.")
        t("theme-save").click()
        expect(t("theme-row")).to_have_count(1)
        expect(t("theme-row")).to_contain_text(THEME)

    def ideas() -> None:
        calendar()
        expect(t("backlog-panel")).to_be_visible()
        for text, pinned in IDEAS:
            t("idea-add").click()
            t("idea-text").fill(text)
            t("idea-pinned").set_checked(pinned)
            t("idea-save").click()
            expect(t("idea-form")).to_have_count(0)
            expect(t("idea-row").filter(has_text=text)).to_have_count(1)
        expect(page.locator("[data-testid=idea-row][data-pinned=true]")).to_have_count(1)

    # ---------------------------------------------------------------- the weekly batch
    def propose() -> None:
        calendar("?tab=batch")
        expect(t("batch-empty")).to_be_visible()
        t("propose-week").click()
        expect(t("batch-progress")).to_be_visible(timeout=20_000)
        run.shot(page, "p2-batch-proposing")
        page.wait_for_function(
            "(() => { const v = document.querySelector('[data-testid=batch-view] [data-batch-id]');"
            " return (v && v.dataset.status !== 'proposing')"
            " || document.querySelector('[data-testid=batch-job-error]'); })()",
            timeout=PROPOSE_TIMEOUT_MS)
        if t("batch-job-error").count():
            raise AssertionError("the proposal failed: " + t("batch-job-error").inner_text()[:600])
        batch_id = t("batch-view").locator("[data-batch-id]").get_attribute("data-batch-id") or ""
        batch.update(api(server, f"/api/weekly-batches/{batch_id}"))
        ids["batch"], ids["week"] = batch_id, batch["week_start"]
        assert batch["status"] == "proposed", batch["status"]
        assert len(batch["items"]) == len(CADENCE), f"{len(batch['items'])} slots in the batch"
        unfilled = [item["starts_at"] for item in batch["items"] if item["candidate"] is None]
        assert not unfilled, f"slots left open: {unfilled}"
        expect(t("batch-slot")).to_have_count(len(CADENCE))
        expect(t("batch-unfilled")).to_have_count(0)
        expect(t("batch-summary")).to_contain_text(f"{len(CADENCE)} of {len(CADENCE)} open slots")
        pinned = [idea["id"] for idea in api(server, f"/api/ideas?brand_id={brand}&pinned=true")["items"]]
        origins = {(entry or {}).get("origin", {}).get("id") for item in batch["items"]
                   for entry in (item["candidate"], item["alternative"])}
        assert set(pinned) <= origins, f"the pinned idea {pinned} is not proposed"
        run.shot(page, "p2-batch-proposed")

    def curate() -> None:
        items = batch["items"]
        with_alternative = [item for item in items if item["alternative"]]
        assert with_alternative, "no slot has an alternative"
        first = with_alternative[0]
        second = next(item for item in items if item["id"] != first["id"])
        chosen.update({"alternative": first, "rewritten": second})
        row = item_row(first)
        row.get_by_test_id("batch-alternative").click()
        expect(row).to_have_attribute("data-choice", "alternative")
        expect(row).to_have_attribute("data-decision", "accepted")
        expect(row.get_by_test_id("batch-topic")).to_have_text(first["alternative"]["topic"])
        row = item_row(second)
        row.get_by_test_id("batch-rewrite").click()
        row.get_by_test_id("batch-rewrite-text").fill(REWRITE)
        row.get_by_test_id("batch-rewrite-save").click()
        expect(row).to_have_attribute("data-choice", "custom")
        expect(row.get_by_test_id("batch-topic")).to_have_text(REWRITE)
        row.get_by_test_id("batch-direction").click()
        row.get_by_test_id("batch-direction-angle").fill(ANGLE)
        row.get_by_test_id("batch-direction-save").click()
        expect(row.get_by_test_id("batch-direction-shown")).to_contain_text(ANGLE)
        expect(row).to_have_attribute("data-decision", "accepted")
        for item in items:
            if item["id"] in (first["id"], second["id"]):
                continue
            row = item_row(item)
            row.get_by_test_id("batch-skip").click()
            expect(row).to_have_attribute("data-decision", "skipped")
        expect(t("batch-produce")).to_have_text("Produce accepted (2)")
        saved = {item["id"]: item for item in api(server, f"/api/weekly-batches/{ids['batch']}")["items"]}
        assert saved[second["id"]]["topic"] == REWRITE and saved[second["id"]]["direction"].get("angle") == ANGLE
        assert saved[first["id"]]["topic"] == first["alternative"]["topic"]
        assert sum(item["decision"] == "skipped" for item in saved.values()) == len(items) - 2
        run.shot(page, "p2-batch-curated")

    def produce() -> None:
        t("batch-produce").click()
        expect(t("batch-produce-progress")).to_be_visible(timeout=20_000)
        run.shot(page, "p2-batch-producing")
        wanted = [chosen["alternative"]["id"], chosen["rewritten"]["id"]]
        page.wait_for_function(
            "(ids) => ids.every(id => {"
            " const row = document.querySelector(`[data-testid=batch-slot][data-item-id='${id}']`);"
            " return row && (row.dataset.state === 'produced' || row.dataset.state === 'failed'); })",
            arg=wanted, timeout=BATCH_PRODUCE_TIMEOUT_MS)
        saved = {item["id"]: item for item in api(server, f"/api/weekly-batches/{ids['batch']}")["items"]}
        for key, item_id in zip(("alternative", "rewritten"), wanted, strict=True):
            item = saved[item_id]
            assert item["state"] == "produced" and item["post_id"], f"{key}: {item['state']} {item.get('error')}"
            ids[f"post_{key}"] = item["post_id"]
            chosen[key] = item
            row = item_row(item)
            expect(row.get_by_test_id("batch-post-link")).to_have_attribute("href", f"/posts/{item['post_id']}")
        post = api(server, f"/api/posts/{ids['post_rewritten']}")
        assert post["topic"] == REWRITE, post["topic"]
        run.shot(page, "p2-batch-produced")

    def linked_on_slots() -> None:
        calendar(f"?view=week&date={ids['week']}")
        for key in ("alternative", "rewritten"):
            item = chosen[key]
            cell = page.locator(f"[data-testid=slot-cell][data-slot-id='{item['slot_id']}']")
            expect(cell).to_have_attribute("data-status", "produced")
            cell.click()
            expect(t("slot-dialog")).to_be_visible()
            expect(t("slot-post-link")).to_have_attribute("href", f"/posts/{item['post_id']}")
            t("slot-close").click()
            expect(t("slot-dialog")).to_have_count(0)
        expect(page.locator("[data-testid=slot-cell][data-status=skipped]")).to_have_count(len(CADENCE) - 2)
        run.shot(page, "p2-calendar-week")
        calendar(f"?view=month&date={ids['week']}")
        expect(t("view-month")).to_have_attribute("aria-pressed", "true")
        for key in ("alternative", "rewritten"):
            expect(page.locator(f"[data-testid=slot-cell][data-slot-id='{chosen[key]['slot_id']}']")).to_be_visible()
        expect(t("theme-band").first).to_be_visible()
        run.shot(page, "p2-calendar-month")

    # ---------------------------------------------------------------- review
    def submit_both() -> None:
        for key in ("alternative", "rewritten"):
            page.goto(f"{base}/posts/{ids[f'post_{key}']}")
            expect(t("post-page")).to_be_visible(timeout=20_000)
            wait_for_run(page, PRODUCE_TIMEOUT_MS)
            expect(t("post-status")).to_have_attribute("data-status", "draft")
            t("post-submit").click()
            expect(t("post-status")).to_have_attribute("data-status", "in_review", timeout=20_000)
        page.goto(f"{base}/review")
        expect(t("review-page")).to_be_visible()
        for key in ("alternative", "rewritten"):
            row = page.locator(f"[data-testid=queue-row][data-post-id='{ids[f'post_{key}']}']")
            expect(row).to_have_attribute("data-status", "in_review", timeout=20_000)
        run.shot(page, "p2-review-queue")

    def comment_and_request_changes() -> None:
        post_id = ids["post_alternative"]
        page.goto(f"{base}/posts/{post_id}")
        expect(t("post-review")).to_be_visible(timeout=20_000)
        channel = api(server, f"/api/posts/{post_id}")["channels"][0]
        t("comment-anchor").select_option(f"caption:{channel}")
        t("comment-input").fill(COMMENT)
        t("comment-submit").click()
        thread = t("comment-thread").filter(has_text=COMMENT)
        expect(thread).to_have_count(1)
        expect(thread.get_by_test_id("comment-thread-anchor")).to_contain_text("Caption")
        t("request-changes").click()
        t("request-changes-comment").fill(CHANGES)
        t("request-changes-submit").click()
        expect(t("post-status")).to_have_attribute("data-status", "changes_requested", timeout=20_000)
        expect(t("changes-requested-note")).to_contain_text(CHANGES)
        comments = api(server, f"/api/review/posts/{post_id}/comments")["items"]
        anchored = [c for c in comments if c["body"] == COMMENT]
        assert anchored and anchored[0]["anchor"] == {"kind": "caption", "channel": channel}, comments
        assert any(c["kind"] == "change_request" and c["body"] == CHANGES for c in comments), comments
        run.shot(page, "p2-post-comments-changes")

    def approve_the_other() -> None:
        page.goto(f"{base}/posts/{ids['post_rewritten']}")
        expect(t("post-status")).to_have_attribute("data-status", "in_review", timeout=20_000)
        t("post-approve").click()
        page.wait_for_selector("[data-testid=approve-override-dialog], [data-testid=post-status][data-status=approved]",
                               timeout=20_000)
        if t("approve-override-reason").count():
            t("approve-override-reason").fill("Smoke run: the flagged check was looked at and is acceptable here.")
            t("approve-override-confirm").click()
            print("          (the approval asked for an override reason)", flush=True)
        expect(t("post-status")).to_have_attribute("data-status", "approved", timeout=20_000)

    def notifications() -> None:
        page.goto(f"{base}/review")
        panel = t("notifications-panel")
        expect(panel).to_be_visible()
        listed = api(server, "/api/notifications")
        if listed["total"] == 0:
            expect(t("notifications-empty")).to_be_visible()
        else:
            expect(t("notification-row")).to_have_count(min(listed["total"], 20))
        expect(t("notifications-unread")).to_have_attribute(
            "data-count", str(api(server, "/api/notifications/unread-count")["unread"]))
        if not t("queue-filter-status").is_visible():
            t("queue-filters-toggle").locator("summary").click()           # filters are folded away (P3-A)
        t("queue-filter-status").select_option("changes_requested")
        row = page.locator(f"[data-testid=queue-row][data-post-id='{ids['post_alternative']}']")
        expect(row).to_have_attribute("data-status", "changes_requested")
        expect(page.locator(f"[data-testid=queue-row][data-post-id='{ids['post_rewritten']}']")).to_have_count(0)
        run.shot(page, "p2-review-changes-requested")

    # ---------------------------------------------------------------- properties
    def a_property_with_items() -> None:
        page.goto(f"{base}/properties?brand={brand}")
        expect(t("properties-page")).to_be_visible()
        t("property-add").click()
        t("property-kind").select_option("linkedin")
        t("property-url").fill("https://www.linkedin.com/company/smoke-brand")
        t("property-name").fill("Smoke brand on LinkedIn")
        t("property-save").click()
        expect(t("property-row")).to_have_count(1)
        ids["property"] = t("property-detail").get_attribute("data-property-id") or ""
        expect(t("history-panel")).to_be_visible()
        t("history-mode-paste").click()
        t("history-text").fill(HISTORY.read_text(encoding="utf-8"))
        t("history-import").click()
        expect(t("history-imported")).to_have_attribute("data-count", "3", timeout=20_000)
        expect(t("history-error-row")).to_have_count(0)
        expect(t("item-row")).to_have_count(3)
        expect(t("item-row").first.get_by_test_id("item-title")).to_contain_text("five steps")
        run.shot(page, "p2-properties-items")

    def repurpose() -> None:
        item = t("item-row").first
        item.get_by_test_id("item-repurpose").click()
        expect(item.get_by_test_id("repurpose-progress")).to_be_visible(timeout=20_000)
        page.wait_for_selector("[data-testid=candidate-row], [data-testid=repurpose-progress-error]",
                               timeout=REPURPOSE_TIMEOUT_MS)
        if t("repurpose-progress-error").count():
            raise AssertionError("repurposing failed: " + t("repurpose-progress-error").inner_text()[:600])
        rows = item.get_by_test_id("candidate-row")
        assert rows.count() >= 1
        history = " ".join(HISTORY.read_text(encoding="utf-8").split())
        for index in range(rows.count()):
            passage = " ".join(rows.nth(index).get_by_test_id("candidate-passage").inner_text().split())
            assert passage and passage.strip("“”\"") in history, f"a passage not in the item: {passage[:200]!r}"
        first = rows.first
        candidate_id = first.get_attribute("data-candidate-id")
        first.get_by_test_id("candidate-make-idea").click()
        picked = page.locator(f"[data-testid=candidate-row][data-candidate-id='{candidate_id}']")
        expect(picked.get_by_test_id("candidate-idea-link")).to_be_visible(timeout=20_000)
        expect(picked).to_have_attribute("data-status", "picked")
        made = api(server, f"/api/ideas?brand_id={brand}&source=property")["items"]
        assert made, "no idea was made from the candidate"
        run.shot(page, "p2-properties-candidates")

    def coverage() -> None:
        matrix = t("coverage-matrix")
        matrix.scroll_into_view_if_needed()
        expect(matrix).to_be_visible()
        assert t("coverage-cell").count() > 0, "the coverage matrix has no cell"
        t("coverage-window-90").click()
        expect(matrix).to_have_attribute("data-period", "90")
        run.shot(page, "p2-properties-coverage")

    # ---------------------------------------------------------------- learned notes, stubs
    def learned_notes() -> None:
        page.goto(f"{base}/brands/{brand}?section=notes")          # Brand settings › Learned notes (P3-A)
        memory = t("brand-memory")
        memory.scroll_into_view_if_needed()
        expect(memory).to_be_visible()
        expect(memory.get_by_test_id("memory-learn")).to_be_enabled()        # there, and not pressed
        notes = api(server, f"/api/brands/{brand}/memory")
        if notes["total"] == 0:
            expect(t("memory-empty")).to_be_visible()
            expect(t("memory-empty")).to_contain_text("No learned notes yet")
        else:                                                                # a scheduled learning run (A127)
            print(f"          (the scheduled learning run wrote {notes['total']} notes)", flush=True)
            expect(t("memory-note")).to_have_count(notes["total"])
            expect(t("memory-empty")).to_have_count(0)
            for index in range(notes["total"]):
                expect(t("memory-note").nth(index).get_by_test_id("memory-evidence")).to_be_visible()
        run.shot(page, "p2-brand-learned-notes")

    chain(run, [("phase 2: set the time zone (weekly run off)", time_zone),
                ("phase 2: cadence LinkedIn Tue and Thu, X daily", cadence),
                ("phase 2: add a theme", theme),
                ("phase 2: add ideas, one pinned", ideas),
                ("phase 2: propose next week with live steps; every slot filled, the pinned idea in", propose),
                ("phase 2: curate: the alternative on one, a rewritten topic and direction on another, skip the "
                 "rest", curate),
                ("phase 2: produce accepted; the posts link from their batch items", produce),
                ("phase 2: the posts are linked on their calendar slots (week and month)", linked_on_slots),
                ("phase 2: submit both; the review queue shows them", submit_both),
                ("phase 2: a comment on a caption, then request changes", comment_and_request_changes),
                ("phase 2: approve the other", approve_the_other),
                ("phase 2: the review page's notifications panel and the changes-requested filter", notifications)])
    chain(run, [("phase 2: a LinkedIn property with items from a pasted history", a_property_with_items),
                ("phase 2: repurpose an item: candidates with passages; make an idea of one", repurpose),
                ("phase 2: the coverage matrix", coverage)])
    run.step("phase 2: the brand's learned notes (Learn now not pressed)", learned_notes)
    run.step("phase 2: Performance and Connections are still stubs; Connections lists no network",
             lambda: stub_pages(run, page, record=False))


def quickstart_journey(run: Run, server: Server, page: Page, phone: Page) -> None:  # noqa: PLR0915 - one story
    """The quick start: pasted text -> "Build my brand" (real LLM) -> one review screen with no error text ->
    Save -> an image post that renders with its checks; then "Start with defaults" lands on a usable brand.
    The quick-start and review screens are shot at 1280 and 390 px; every page is checked for overflow at 390."""
    base = server.base_url
    t = page.get_by_test_id
    ids: dict[str, str] = {}

    def build() -> None:
        page.goto(base + "/setup")
        expect(t("quickstart")).to_be_visible()
        expect(t("quickstart-build")).to_be_disabled()
        t("quickstart-name").fill(QUICK_BRAND)
        t("quickstart-tab-paste").click()
        t("quickstart-text").fill(QUICK_TEXT)
        run.shot(page, "quickstart")
        t("quickstart-build").click()
        page.wait_for_url(re.compile(r"/setup/br_\w+\?quick=1&job=job_"), timeout=60_000)
        match = re.search(r"/setup/(br_\w+)\?quick=1&job=(job_\w+)", page.url)
        assert match, page.url
        ids["brand"], ids["job"] = match.group(1), match.group(2)
        expect(t("step-progress")).to_be_visible(timeout=20_000)
        run.shot(page, "quickstart-building")
        page.wait_for_selector("[data-testid=quick-review], [data-testid=extract-error]", timeout=EXTRACT_TIMEOUT_MS)
        if t("extract-error").count():
            raise AssertionError("extraction failed: " + t("extract-error").first.inner_text()[:600])

    def review() -> None:
        expect(t("quick-profile")).to_be_visible()
        expect(t("quick-design")).to_be_visible()
        assert t("quick-swatch").count() >= 2, f"{t('quick-swatch').count()} colours on the review"
        page.wait_for_selector("[data-testid=preview-image], [data-testid=preview-error]", timeout=90_000)
        if t("preview-error").count():
            raise AssertionError("the sample did not render: " + t("preview-error").inner_text()[:400])
        page.wait_for_function("(() => { const i = document.querySelector('[data-testid=preview-image]');"
                               " return i && i.complete && i.naturalWidth > 0; })()")
        review = t("quick-review")
        # no error text anywhere a person reads: no alert, no issue list, no failed check, no "error" wording
        assert review.get_by_role("alert").count() == 0, review.get_by_role("alert").first.inner_text()[:300]
        assert page.locator("[data-testid=design-issue]").count() == 0
        assert review.locator("[data-testid^=preflight-rule-][data-status=fail]").count() == 0, \
            review.get_by_test_id("preflight-list").inner_text()[:800]
        for part in ("quick-profile", "quick-design"):
            words = t(part).inner_text()
            assert not re.search(r"\berror", words, re.I), f"{part}: {words[:300]}"
        expect(t("quick-save")).to_be_enabled()
        run.shot(page, "quickstart-review")

    def save() -> None:
        t("quick-save").click()
        expect(t("toast").filter(has_text="Brand saved")).to_be_visible(timeout=30_000)
        page.wait_for_url(f"**/brands/{ids['brand']}")
        expect(t("brand-version")).to_have_text("Version 1")
        expect(t("brand-readiness")).to_have_text("Ready for posts")
        run.visited.append(f"/brands/{ids['brand']}")

    def image_post() -> None:
        t("nav-create").first.click()
        page.wait_for_url("**/create")
        expect(t("create-form")).to_be_visible()
        t("create-topic").fill(QUICK_TOPIC)
        pick_format(page, "image")
        open_more_options(page)
        for channel in ("linkedin", "x", "instagram"):
            t(f"channel-{channel}").set_checked(channel == "linkedin")
        t("create-submit").click()
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=30_000)
        ids["post"] = page.url.rstrip("/").rsplit("/", 1)[1]
        expect(t("step-progress")).to_be_visible(timeout=20_000)
        wait_for_run(page, PRODUCE_TIMEOUT_MS)
        expect(t("asset-status")).to_have_attribute("data-status", "ready")
        page.wait_for_function("(() => { const i = document.querySelector('[data-testid=asset-image]');"
                               " return i && i.complete && i.naturalWidth > 0; })()")
        rows = t("asset-panel").locator("[data-testid^=preflight-rule-]")
        assert rows.count() >= 15, f"{rows.count()} check rows"
        statuses = rows.evaluate_all("nodes => nodes.map(n => n.dataset.testid.replace('preflight-rule-', '') + "
                                     "'=' + n.dataset.status)")
        assert not [status for status in statuses if status.endswith("=fail")], statuses
        assert "logo=warn" in statuses, statuses             # no logo yet: the wordmark stands in, a warning
        expect(t("asset-panel").get_by_test_id("preflight-summary")).to_have_text("All checks passed")
        run.shot(page, "quickstart-post")
        run.visited.append(f"/posts/{ids['post']}")

    def start_with_defaults() -> None:
        page.goto(base + "/setup")
        expect(t("quickstart")).to_be_visible()
        t("quickstart-name").fill(DEFAULTS_BRAND)
        t("quickstart-defaults").click()
        page.wait_for_url(re.compile(r"/brands/br_"), timeout=30_000)
        ids["defaults"] = page.url.rstrip("/").rsplit("/", 1)[1]
        expect(t("brand-version")).to_have_text("Version 1")
        expect(t("brand-readiness")).to_have_text("Ready for posts")
        detail = api(server, f"/api/brands/{ids['defaults']}")
        assert detail["readiness"]["ready"] and not [issue for issue in detail["readiness"]["issues"]
                                                     if issue["severity"] == "error"]
        assert detail["fonts"], "the starter's bundled font was not attached"
        run.shot(page, "quickstart-defaults-brand")
        run.visited.append(f"/brands/{ids['defaults']}")

    def phone_screens() -> None:
        def check(name: str) -> None:
            phone.wait_for_timeout(500)
            extra = overflow(phone)
            if extra > 0:
                run.problems.append(f"horizontal overflow of {extra} px at 390 px on {name}")

        p = phone.get_by_test_id
        phone.goto(base + "/setup")
        expect(p("quickstart")).to_be_visible()
        p("quickstart-name").fill(QUICK_BRAND)
        p("quickstart-tab-paste").click()
        p("quickstart-text").fill(QUICK_TEXT)
        check("/setup (quick start)")
        run.shot(phone, "phone-quickstart")
        phone.goto(f"{base}/setup/{ids['brand']}?quick=1&job={ids['job']}")
        expect(p("quick-review")).to_be_visible(timeout=30_000)
        phone.wait_for_selector("[data-testid=preview-image], [data-testid=preview-error]", timeout=90_000)
        check("the quick-start review")
        run.shot(phone, "phone-quickstart-review")
        for path in (f"/brands/{ids['brand']}", f"/posts/{ids['post']}", f"/brands/{ids['defaults']}"):
            phone.goto(base + path)
            phone.wait_for_load_state("networkidle")
            check(path)

    steps = [("quick start: paste a source, Build my brand (real LLM), live steps", build),
             ("quick start: one review screen with no error text and a sample", review),
             ("quick start: Save; the brand page shows version 1, ready", save),
             ("quick start: an image post renders with its checks (wordmark: a warning)", image_post),
             ("quick start: Start with defaults lands on a usable brand", start_with_defaults),
             ("quick start: the screens at 390 px, no horizontal scroll", phone_screens)]
    chain(run, steps)


def phase3_journey(run: Run, server: Server, page: Page, phone: Page) -> None:  # noqa: PLR0915 - one story
    """Phase 3: the import screen offers every source and the Zer0 state; "Start with defaults"; Brand settings
    section by section with motion; an image post from the one prompt box -> "Make a video" (brand motion,
    count-up) -> the video editor: live preview, three variants side by side, use one, save and render, export
    sizes -> an animation from an idea (the real LLM writes it, the browser checks it) -> its editor with its
    checks -> every new page at 390 px. No JS error anywhere, no horizontal scroll."""
    base = server.base_url
    t = page.get_by_test_id
    ids: dict[str, str] = {}

    def import_screen() -> None:
        page.goto(base + "/setup")
        expect(t("quickstart")).to_be_visible()
        for key in ("figma", "google", "website", "upload", "paste"):
            expect(t(f"quickstart-tab-{key}")).to_be_visible()
        t("quickstart-tab-figma").click()
        expect(t("quickstart-needs-connection")).to_be_visible()      # developer mode: not connected, a fallback
        run.shot(page, "p3-import")
        t("quickstart-name").fill(P3_BRAND)
        t("quickstart-defaults").click()
        page.wait_for_url(re.compile(r"/brands/br_"), timeout=30_000)
        ids["brand"] = page.url.rstrip("/").split("?")[0].rsplit("/", 1)[1]
        expect(t("brand-readiness")).to_have_text("Ready for posts")

    def brand_settings() -> None:
        for key in BRAND_SECTIONS:
            t(f"brand-tab-{key}").click()
            expect(t(f"brand-panel-{key}")).to_be_visible()
        t("brand-tab-motion").click()
        t("motion-style").select_option("wipe")
        expect(t("brand-save-bar")).to_be_visible()
        run.shot(page, "p3-brand-motion")
        t("brand-save").click()
        expect(t("toast").filter(has_text="Brand saved")).to_be_visible(timeout=30_000)
        expect(t("brand-version")).to_have_text("Version 2")
        assert api(server, f"/api/brands/{ids['brand']}")["design_system"]["motion"]["style"] == "wipe"
        run.visited.append(f"/brands/{ids['brand']}")

    def image_post() -> None:
        t("nav-create").first.click()
        page.wait_for_url("**/create")
        t("create-topic").fill(P3_TOPIC)
        pick_format(page, "image")
        run.shot(page, "p3-create")
        t("create-submit").click()
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=30_000)
        ids["image"] = page.url.rstrip("/").rsplit("/", 1)[1]
        wait_for_run(page, PRODUCE_TIMEOUT_MS)
        expect(t("asset-status")).to_have_attribute("data-status", "ready")

    def make_video() -> None:
        t("post-make-video").click()
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=30_000)
        page.wait_for_function(f"!location.pathname.endsWith('{ids['image']}')")
        ids["video"] = page.url.rstrip("/").rsplit("/", 1)[1]
        wait_for_run(page, VIDEO_TIMEOUT_MS)
        expect(t("asset-status")).to_have_attribute("data-status", "ready")
        expect(t("video-brand-motion")).to_be_visible()
        run.shot(page, "p3-video-post")
        run.visited.append(f"/posts/{ids['video']}")

    def editor() -> None:
        t("post-open-editor").click()
        page.wait_for_url(f"**/posts/{ids['video']}/video")
        expect(t("video-preview")).to_be_visible(timeout=30_000)
        page.wait_for_selector("[data-testid=video-preview] iframe", timeout=30_000)
        frame = page.frame_locator("[data-testid=video-preview] iframe")
        expect(frame.locator("[data-scene]").first).to_be_attached(timeout=15_000)
        t("video-make-variants").click()
        expect(t("video-variant")).to_have_count(3, timeout=30_000)
        run.shot(page, "p3-editor-variants")
        t("video-variant-use-1").click()
        t("video-speed").fill("1.5")
        t("scene-headline").first.fill("68% of AI pilots now reach production")
        t("video-save").click()
        expect(t("video-job")).to_have_attribute("data-status", "succeeded", timeout=VIDEO_TIMEOUT_MS)
        asset = api(server, f"/api/posts/{ids['video']}")["assets"][0]
        assert asset["spec"]["speed"] == 1.5 and asset["spec"]["style"] is not None, asset["spec"]
        assert asset["spec"]["scenes"][0]["slide"]["headline"] == "68% of AI pilots now reach production"
        expect(t("video-export-row").first).to_be_visible()
        run.visited.append(f"/posts/{ids['video']}/video")

    def animation() -> None:
        t("nav-create").first.click()
        page.wait_for_url("**/create")
        t("create-topic").fill(P3_IDEA)
        pick_format(page, "animation")
        t("direction-notes").fill("Calm and precise.")
        t("create-submit").click()
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=30_000)
        ids["animation"] = page.url.rstrip("/").rsplit("/", 1)[1]
        wait_for_run(page, ANIMATION_TIMEOUT_MS)
        expect(t("asset-status")).to_have_attribute("data-status", re.compile("ready|flagged"))
        t("asset-open-editor").click()
        page.wait_for_url(f"**/posts/{ids['animation']}/video")
        page.wait_for_selector("[data-testid=video-preview] iframe", timeout=30_000)
        expect(t("animation-checks")).to_be_visible()
        run.shot(page, "p3-animation-editor")
        run.visited.extend([f"/posts/{ids['animation']}", f"/posts/{ids['animation']}/video"])

    def phone_screens() -> None:
        for path in ("/setup", "/create", f"/brands/{ids['brand']}?section=motion", *run.visited[-4:]):
            phone.goto(base + path)
            phone.wait_for_load_state("networkidle")
            phone.wait_for_timeout(600)
            extra = overflow(phone)
            if extra > 0:
                run.problems.append(f"horizontal overflow of {extra} px at 390 px on {path}")
        run.shot(phone, "p3-phone-editor")

    chain(run, [("phase 3: the import screen shows every source and the Zer0 state; defaults", import_screen),
                ("phase 3: Brand settings section by section; motion edited and saved", brand_settings),
                ("phase 3: an image post from the one prompt box", image_post),
                ("phase 3: Make a video (brand motion)", make_video),
                ("phase 3: the video editor: live preview, three variants, speed, text, save and render", editor),
                ("phase 3: an animation from an idea (real LLM), checked, in its editor", animation),
                ("phase 3: the new screens at 390 px", phone_screens)])


def phase2_phone_pass(run: Run, server: Server, phone: Page, ids: dict[str, str]) -> None:
    """The Phase 2 screens again at 390 px: a screenshot of each and no horizontal scroll anywhere."""
    t = phone.get_by_test_id
    base = server.base_url
    brand, week = ids["brand"], ids.get("week", "")

    def visit(name: str, path: str, ready: str) -> None:
        phone.goto(base + path)
        expect(t(ready).first).to_be_visible(timeout=20_000)
        check_and_shoot(name, path)

    def check_and_shoot(name: str, where: str) -> None:
        phone.wait_for_timeout(500)
        extra = overflow(phone)
        if extra > 0:
            run.problems.append(f"horizontal overflow of {extra} px at 390 px on {where}")
        run.shot(phone, name)

    def screens() -> None:
        date = f"&date={week}" if week else ""
        visit("p2-phone-calendar-month", f"/calendar?view=month{date}", "calendar-main")
        visit("p2-phone-calendar-week", f"/calendar?view=week{date}", "calendar-main")
        visit("p2-phone-batch", "/calendar?tab=batch", "batch-panel")
        visit("p2-phone-cadence", "/calendar?tab=cadence", "cadence-panel")
        visit("p2-phone-themes", "/calendar?tab=themes", "themes-panel")
        visit("p2-phone-settings", "/calendar?tab=settings", "settings-timezone")
        visit("p2-phone-review-queue", "/review", "review-queue")
        for key in ("post_alternative", "post_rewritten"):
            if ids.get(key):
                visit(f"p2-phone-{key.replace('_', '-')}", f"/posts/{ids[key]}", "post-review")
        visit("p2-phone-properties-items", f"/properties?brand={brand}", "properties-page")
        if t("item-candidates").count():
            t("item-candidates").first.click()
            expect(t("candidate-row").first).to_be_visible(timeout=20_000)
            check_and_shoot("p2-phone-properties-candidates", "/properties (candidates)")
        if t("coverage-matrix").count():
            t("coverage-matrix").scroll_into_view_if_needed()
            check_and_shoot("p2-phone-properties-coverage", "/properties (coverage)")
        visit("p2-phone-brand-learned-notes", f"/brands/{brand}?section=notes", "brand-memory")

    run.step("phase 2 screens at 390 px: screenshots, no horizontal scroll", screens)


def phone_pass(run: Run, server: Server, phone: Page, ids: dict[str, str]) -> None:
    """Every visited page again at 390 px: no horizontal scroll anywhere."""
    t = phone.get_by_test_id

    def check(name: str) -> None:
        phone.wait_for_timeout(500)
        extra = overflow(phone)
        if extra > 0:
            run.problems.append(f"horizontal overflow of {extra} px at 390 px on {name}")

    def pages() -> None:
        for path in dict.fromkeys(run.visited):
            phone.goto(server.base_url + path)
            phone.wait_for_load_state("networkidle")
            if path.startswith("/brands/"):
                for tab in BRAND_SECTIONS:
                    t(f"brand-tab-{tab}").click()
                    check(f"{path} ({tab})")
                run.shot(phone, "phone-brand")
            elif path.startswith("/posts/"):
                expect(t("post-page")).to_be_visible(timeout=20_000)
                check(path)
                if t("asset-edit").count() and t("asset-edit").is_enabled():
                    t("asset-edit").click()
                    check(f"{path} (editing the visual)")
                run.shot(phone, "phone-post")
            else:
                check(path)
                if path in ("/create", "/library"):
                    run.shot(phone, f"phone-{path.strip('/')}")
        phone.goto(server.base_url + "/library")
        expect(t("nav-menu-button")).to_be_visible()
        check("/library")
        t("nav-menu-button").click()
        expect(t("mobile-nav")).to_be_visible()
        check("the open menu")

    def wizard() -> None:
        phone.goto(server.base_url + "/setup")
        expect(t("quickstart-name")).to_be_visible()
        check("/setup")
        phone.goto(server.base_url + "/setup?advanced=1")
        expect(t("brand-name")).to_be_visible()
        check("/setup?advanced=1")
        if ids.get("brand"):
            phone.goto(f"{server.base_url}/setup/{ids['brand']}")
            for number in range(1, 8):
                t(f"wizard-step-{number}").click()
                check(f"/setup/<brand> step {number}")
            run.shot(phone, "phone-wizard")

    run.step("every visited page at 390 px has no horizontal scroll", pages)
    run.step("the wizard at 390 px has no horizontal scroll", wizard)


# ==================================================================== Phase 4: the founder's whole week

P4_BRAND = "Northwind Studio"
P4_TEXT = ("Northwind Studio builds booking software for independent yoga and pilates studios. We sound friendly, "
           "plain and encouraging, never salesy. Our audience is studio owners who run classes themselves. Colours: "
           "Night #1B2A41 for headlines and dark grounds, Mist #EEF2F5 for light grounds, Coral #F2765A as the one "
           "highlight. We use Montserrat for everything.")
P4_TOPIC = ("In our 2026 survey of 310 independent studios, 58% filled more classes after they added online "
            "booking. Lead with the number and say what to try first.")
P4_NUMBERS = {"impressions": "1840", "reactions": "96", "comments": "14", "shares": "9", "clicks": "31", "saves": "12"}
SCREENS = REPO_ROOT / "data" / "screens"


class Effort:
    """What a person had to do: clicks and typed or chosen fields, per step of the journey."""

    def __init__(self) -> None:
        self.steps: dict[str, dict[str, int]] = {}
        self.current = "start"

    def at(self, name: str) -> None:
        self.current = name
        self.steps.setdefault(name, {"clicks": 0, "fields": 0})

    def click(self, locator: Any, **kwargs: Any) -> None:
        locator.click(**kwargs)
        self.steps.setdefault(self.current, {"clicks": 0, "fields": 0})["clicks"] += 1

    def fill(self, locator: Any, value: str) -> None:
        locator.fill(value)
        self.steps.setdefault(self.current, {"clicks": 0, "fields": 0})["fields"] += 1

    def select(self, locator: Any, value: str) -> None:
        locator.select_option(value)
        self.steps.setdefault(self.current, {"clicks": 0, "fields": 0})["fields"] += 1

    def totals(self) -> dict[str, int]:
        return {key: sum(step[key] for step in self.steps.values()) for key in ("clicks", "fields")}


def phase4_journey(run: Run, server: Server, page: Page, phone: Page, tag: str) -> dict[str, Any]:  # noqa: PLR0915
    """A brand-new solo founder, start to finish: quick start from pasted text -> an image post -> make it a
    video -> approve -> the pack -> mark every channel as published -> type the numbers -> Performance ->
    propose next week. Every click and field is counted (``Effort``); each screen is shot at 1280 and 390 px into
    ``data/screens/p4-<tag>-*.png``. No JS error, no 390 px overflow."""
    base = server.base_url
    t = page.get_by_test_id
    effort = Effort()
    ids: dict[str, str] = {}
    SCREENS.mkdir(parents=True, exist_ok=True)
    count = {"n": 0}

    def shoot(name: str, path: str | None = None) -> None:
        count["n"] += 1
        stem = f"p4-{tag}-{count['n']:02d}-{name}"
        page.wait_for_timeout(300)
        page.screenshot(path=str(SCREENS / f"{stem}-1280.png"), full_page=True)
        phone.goto(base + (path or page.url.replace(base, "")))
        phone.wait_for_load_state("networkidle")
        phone.wait_for_timeout(500)
        phone.screenshot(path=str(SCREENS / f"{stem}-390.png"), full_page=True)
        if overflow(phone) > 0:
            run.problems.append(f"[phone] {path or page.url}: horizontal overflow {overflow(phone)} px")
        run.shot(page, f"p4-{name}")

    def quick_start() -> None:
        effort.at("quick start")
        page.goto(base + "/")
        page.wait_for_url(re.compile(r"/setup"), timeout=20_000)
        effort.fill(t("quickstart-name"), P4_BRAND)
        if t("quickstart-text").count() == 0 or not t("quickstart-text").is_visible():
            effort.click(t("quickstart-tab-paste"))
        effort.fill(t("quickstart-text"), P4_TEXT)
        shoot("quickstart", "/setup")
        effort.click(t("quickstart-build"))
        page.wait_for_url(re.compile(r"/setup/br_\w+"), timeout=60_000)
        ids["brand"] = re.search(r"/setup/(br_\w+)", page.url).group(1)  # type: ignore[union-attr]
        page.wait_for_selector("[data-testid=quick-review], [data-testid=extract-error]", timeout=EXTRACT_TIMEOUT_MS)
        if t("extract-error").count():
            raise AssertionError("extraction failed: " + t("extract-error").first.inner_text()[:600])
        page.wait_for_selector("[data-testid=preview-image], [data-testid=preview-error]", timeout=90_000)
        shoot("review")
        effort.click(t("quick-save"))
        page.wait_for_url(re.compile(r"/brands/br_|/create"), timeout=30_000)

    def image_post() -> None:
        effort.at("image post")
        if "/create" not in page.url:
            effort.click(t("nav-create").first)
            page.wait_for_url("**/create")
        expect(t("create-form")).to_be_visible()
        effort.fill(t("create-topic"), P4_TOPIC)
        shoot("create", "/create")
        effort.click(t("create-submit"))
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=30_000)
        ids["image"] = page.url.rstrip("/").rsplit("/", 1)[1].split("#")[0]
        wait_for_run(page, PRODUCE_TIMEOUT_MS)
        expect(t("asset-status")).to_have_attribute("data-status", re.compile("ready|flagged"))
        shoot("image-post")

    def video() -> None:
        effort.at("make it a video")
        effort.click(t("post-make-video"))
        page.wait_for_function(f"!location.pathname.endsWith('{ids['image']}')", timeout=30_000)
        ids["video"] = page.url.rstrip("/").rsplit("/", 1)[1].split("#")[0]
        wait_for_run(page, VIDEO_TIMEOUT_MS)
        expect(t("asset-status")).to_have_attribute("data-status", re.compile("ready|flagged"))
        shoot("video-post")

    def approve() -> None:
        effort.at("approve")
        if t("post-approve").count() == 0:
            effort.click(t("post-submit"))
            expect(t("post-approve")).to_be_visible(timeout=20_000)
        effort.click(t("post-approve"))
        if t("approve-override-reason").count():
            effort.fill(t("approve-override-reason"), "Looked at the flagged check; it is fine for this post.")
            effort.click(t("approve-override-confirm"))
        expect(t("post-status")).to_have_attribute("data-status", re.compile("approved|scheduled"), timeout=20_000)

    def pack_and_publish() -> None:
        effort.at("pack and mark published")
        channels = api(server, f"/api/posts/{ids['video']}")["channels"]
        ids["channels"] = ",".join(channels)
        first = t(f"pack-channel-{channels[0]}")
        expect(first).to_be_visible(timeout=30_000)
        effort.click(first.get_by_test_id("pack-copy-caption"))
        expect(t("toast").filter(has_text="Caption copied").last).to_be_visible()
        href = t("pack-download-all").get_attribute("href") or ""
        status, body = fetch(page, server, href)
        assert status == 200 and zipfile.ZipFile(io.BytesIO(body)).namelist(), "the whole pack is empty"
        assert any(name.endswith(".mp4") for name in zipfile.ZipFile(io.BytesIO(body)).namelist())
        shoot("pack", f"/posts/{ids['video']}#pack")
        for channel in channels:
            effort.fill(t(f"publish-url-{channel}"), f"https://{channel}.example.com/posts/northwind-58")
            effort.click(t(f"publish-mark-{channel}"))
            expect(t(f"publish-status-{channel}")).to_have_attribute("data-status", "published", timeout=20_000)
        expect(t("post-status")).to_have_attribute("data-status", "published", timeout=20_000)
        shoot("published", f"/posts/{ids['video']}#pack")

    def numbers() -> None:
        effort.at("type the numbers")
        channel = ids["channels"].split(",")[0]
        panel = t("metrics-panel")
        expect(panel).to_be_visible(timeout=20_000)
        for field, value in P4_NUMBERS.items():
            effort.fill(t(f"metrics-{channel}-{field}"), value)
        effort.click(t(f"metrics-save-{channel}"))
        expect(t(f"metrics-latest-{channel}")).to_contain_text("1,840", timeout=20_000)
        saved = api(server, f"/api/posts/{ids['video']}/metrics")["channels"][0]["latest"]
        assert saved["impressions"] == 1840 and saved["origin"] == "typed", saved

    def performance() -> None:
        effort.at("see performance")
        sidebar = t("sidebar")
        if sidebar.get_by_test_id("nav-performance").count() == 0 or \
                not sidebar.get_by_test_id("nav-performance").is_visible():
            effort.click(sidebar.get_by_test_id("nav-more"))
        effort.click(sidebar.get_by_test_id("nav-performance"))
        page.wait_for_url("**/performance*")
        channel = ids["channels"].split(",")[0]
        expect(t(f"perf-channel-{channel}")).to_be_visible(timeout=20_000)
        expect(t(f"perf-channel-{channel}")).to_contain_text("1,840")
        shoot("performance", "/performance")

    def propose_next_week() -> None:
        effort.at("propose next week")
        effort.click(t("nav-calendar").first)
        page.wait_for_url("**/calendar*")
        # count() does not wait: let each screen load first, or a slow render silently skips the cadence
        expect(t("calendar-tab-cadence")).to_be_visible()
        if t("tz-use-browser").count():
            effort.click(t("tz-use-browser"))
            expect(t("tz-prompt")).to_have_count(0)
        effort.click(t("calendar-tab-cadence"))
        expect(t("cadence-empty").or_(t("cadence-list"))).to_be_visible()
        if t("cadence-row").count() == 0:
            for number, weekday in enumerate((1, 3), start=1):
                effort.click(t("cadence-add"))
                form = t("cadence-form")
                effort.select(form.get_by_test_id("cadence-channel"), "linkedin")
                effort.select(form.get_by_test_id("cadence-weekday"), str(weekday))
                effort.fill(form.get_by_test_id("cadence-time"), "09:00")
                effort.click(form.get_by_test_id("cadence-save"))
                expect(t("cadence-form")).to_have_count(0)
                expect(t("cadence-row")).to_have_count(number)
        effort.click(t("calendar-tab-batch"))
        shoot("calendar", "/calendar")
        effort.click(t("propose-week"))
        page.wait_for_function(
            "(() => { const v = document.querySelector('[data-testid=batch-view] [data-batch-id]');"
            " return (v && v.dataset.status !== 'proposing')"
            " || document.querySelector('[data-testid=batch-job-error]'); })()", timeout=PROPOSE_TIMEOUT_MS)
        if t("batch-job-error").count():
            raise AssertionError("the proposal failed: " + t("batch-job-error").inner_text()[:600])
        expect(t("batch-slot").first).to_be_visible()
        shoot("week-proposed")

    def upload_post() -> None:
        effort.at("upload a post made elsewhere")
        from PIL import Image

        made = SCREENS / f"p4-{tag}-upload-input.png"
        Image.new("RGB", (1080, 1350), (27, 42, 65)).save(made)
        effort.click(t("nav-create").first)
        page.wait_for_url("**/create")
        effort.click(t("create-upload-link"))
        page.wait_for_url("**/upload*")
        t("upload-files").set_input_files(str(made))
        effort.fill(t("upload-caption"), "Made in Claude: 58% of studios filled more classes. #Studios")
        shoot("upload", "/upload")
        effort.click(t("upload-submit"))
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=60_000)
        ids["upload"] = page.url.rstrip("/").rsplit("/", 1)[1].split("#")[0]
        expect(t("post-uploaded-badge")).to_be_visible(timeout=20_000)
        if t("post-approve").count() == 0:
            effort.click(t("post-submit"))
            expect(t("post-approve")).to_be_visible(timeout=20_000)
        effort.click(t("post-approve"))
        expect(t("pack-channel-linkedin")).to_be_visible(timeout=30_000)
        effort.fill(t("publish-url-linkedin"), "https://www.linkedin.com/feed/update/urn:li:share:58")
        effort.click(t("publish-mark-linkedin"))
        expect(t("post-status")).to_have_attribute("data-status", "published", timeout=20_000)
        shoot("upload-published", f"/posts/{ids['upload']}#pack")

    chain(run, [(f"phase 4 ({tag}): quick start from pasted text", quick_start),
                (f"phase 4 ({tag}): an image post from one prompt", image_post),
                (f"phase 4 ({tag}): make it a video", video),
                (f"phase 4 ({tag}): approve", approve),
                (f"phase 4 ({tag}): the pack; copy; download all; mark every channel published", pack_and_publish),
                (f"phase 4 ({tag}): type its numbers", numbers),
                (f"phase 4 ({tag}): Performance shows them", performance),
                (f"phase 4 ({tag}): propose next week", propose_next_week)])
    run.step(f"phase 4 ({tag}): upload a post made elsewhere; approve; mark published", upload_post)
    report = {"tag": tag, "totals": effort.totals(), "steps": effort.steps}
    (SCREENS / f"p4-{tag}-effort.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"ui_smoke: founder journey ({tag}): {report['totals']['clicks']} clicks, "
          f"{report['totals']['fields']} fields", flush=True)
    for name, step in effort.steps.items():
        print(f"    {name}: {step['clicks']} clicks, {step['fields']} fields", flush=True)
    return report


# --- A222-A229: posting through Zernio (the fake) ------------------------------------------------------------------

# A deployment key in .env must never serve a journey (and the real zernio.com is never called): a blank key
# (whitespace: an empty value would be ignored and .env used) and a base nobody answers on.
NO_ZERNIO = {"CONTENT0_ZERNIO_API_KEY": " ", "CONTENT0_ZERNIO_API_BASE": "http://127.0.0.1:9/api/v1",
             "CONTENT0_FIGMA_TOKEN": " ", "CONTENT0_FIGMA_API_BASE": "http://127.0.0.1:9/v1"}
ZERNIO_KEY = "zk_test_key"
ZERNIO_SECRET = "e2e-webhook-secret-not-real"
ZERNIO_PAGE = "Acme Robotics"
ZERNIO_PERSONAL = "Ada Founder"
ZERNIO_CAPTION = "Robots in small warehouses: 3 lessons from our first year. #Warehouses"
ZERNIO_TITLE = "Robots in small warehouses"


def post_json(url: str, body: dict[str, Any]) -> Any:
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - loopback only
        return json.load(response)


def start_fake(module: str = "fake_zernio", probe: str = "/_fake/requests") -> tuple[Any, int]:
    """``python -m tests.fakes.<module>`` on a free port; waits until it answers."""
    import subprocess

    port = free_port()
    process = subprocess.Popen(["uv", "run", "python", "-m", f"tests.fakes.{module}", "--port", str(port)],  # noqa: S603, S607
                               cwd=REPO_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                               start_new_session=True)
    deadline = time.time() + 60
    while True:
        if process.poll() is not None:
            raise RuntimeError(f"{module} exited with code {process.returncode}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{probe}", timeout=2):  # noqa: S310
                return process, port
        except OSError:
            if time.time() > deadline:
                stop(process)
                raise RuntimeError(f"{module} did not start in 60 s") from None
            time.sleep(0.3)


def zernio_journey(run: Run, server: Server, page: Page, phone: Page, fake_port: int, tag: str) -> None:  # noqa: PLR0915
    base = server.base_url
    fake = f"http://127.0.0.1:{fake_port}"
    t = page.get_by_test_id
    ids: dict[str, str] = {}
    SCREENS.mkdir(parents=True, exist_ok=True)
    count = {"n": 0}

    def shoot(name: str, path: str | None = None, phone_check: Callable[[], None] | None = None) -> None:
        count["n"] += 1
        stem = f"zernio-{tag}-{count['n']:02d}-{name}"
        page.wait_for_timeout(300)
        page.screenshot(path=str(SCREENS / f"{stem}-1280.png"), full_page=True)
        target = path or page.url.replace(base, "")
        phone.goto(base + target)
        phone.reload()                                  # a goto that only changes the #hash does not load the page
        phone.wait_for_load_state("networkidle")
        if phone_check:
            phone_check()
        phone.wait_for_timeout(500)
        phone.screenshot(path=str(SCREENS / f"{stem}-390.png"), full_page=True)
        if overflow(phone) > 0:
            run.problems.append(f"[phone] {target}: horizontal overflow {overflow(phone)} px")
        run.visited.append(target)

    def brand() -> None:
        page.goto(base + "/setup")
        expect(t("quickstart")).to_be_visible()
        t("quickstart-name").fill("Acme Robotics")
        t("quickstart-defaults").click()
        page.wait_for_url(re.compile(r"/brands/br_"), timeout=30_000)
        ids["brand"] = page.url.rstrip("/").rsplit("/", 1)[1]

    def connect_key() -> None:
        page.goto(base + "/connections")
        card = t("conn-posting")
        expect(card).to_have_attribute("data-state", "not_connected")
        expect(t("publisher-line")).to_be_visible()
        t("conn-posting-key").fill("zk_wrong_key_123")
        t("conn-posting-connect").click()
        expect(t("conn-posting-error")).to_be_visible()             # the 422's message, in place
        # the browser logs that expected 422 as a console error: it is the point of this check, not a problem
        run.problems[:] = [item for item in run.problems
                           if not ("status of 422" in item and "/api/posting-service" in item)]
        t("conn-posting-key").fill(ZERNIO_KEY)
        t("conn-posting-connect").click()
        expect(card).to_have_attribute("data-state", "connected")
        expect(t("conn-posting-status")).to_have_text(f"Zernio connected · key …{ZERNIO_KEY[-4:]}")
        expect(t("conn-publisher")).to_have_attribute("data-state", "connected")
        expect(t("publisher-line")).to_have_count(0)
        expect(t("conn-posting-webhook")).to_contain_text("/hooks/zernio/")

    def pick_page() -> None:
        row = t("conn-posting-channel-linkedin")
        expect(row).to_have_attribute("data-state", "not_connected")
        select = t("conn-posting-account-linkedin")
        personal = select.locator("option", has_text=ZERNIO_PERSONAL)
        expect(personal).to_have_count(1)
        assert personal.is_disabled(), "the personal LinkedIn profile must not be selectable"
        expect(t("conn-posting-note-linkedin")).to_contain_text("personal profile")
        option = select.locator("option", has_text=ZERNIO_PAGE)
        select.select_option(option.get_attribute("value"))
        t("conn-posting-use-linkedin").click()
        expect(row).to_have_attribute("data-state", "connected", timeout=20_000)
        expect(row).to_contain_text(ZERNIO_PAGE)
        expect(t("conn-posting-channel-x")).to_have_attribute("data-state", "not_connected")
        expect(t("conn-posting-connect-x")).to_have_text("Connect X")
        shoot("connections", "/connections")

    def approved_post() -> None:
        from PIL import Image

        made = SCREENS / f"zernio-{tag}-upload-input.png"
        Image.new("RGB", (1080, 1350), (27, 42, 65)).save(made)
        page.goto(base + "/upload")
        t("upload-files").set_input_files(str(made))
        t("upload-caption").fill(ZERNIO_CAPTION)
        if t("upload-title").count() and t("upload-title").is_visible():
            t("upload-title").fill(ZERNIO_TITLE)
        t("upload-submit").click()
        page.wait_for_url(re.compile(r"/posts/po_"), timeout=60_000)
        ids["post"] = page.url.rstrip("/").rsplit("/", 1)[1].split("#")[0]
        if t("post-approve").count() == 0:
            t("post-submit").click()
            expect(t("post-approve")).to_be_visible(timeout=20_000)
        t("post-approve").click()
        expect(t("post-status")).to_have_attribute("data-status", "approved", timeout=20_000)

    def schedule() -> None:
        expect(t("publish-publisher-state")).to_have_attribute("data-service", "zernio", timeout=20_000)
        expect(t("publish-row-linkedin")).to_have_attribute("data-service", "zernio")
        expect(t("publish-now-linkedin")).to_be_visible()
        t("publish-schedule").click()
        tomorrow = (dt.datetime.now() + dt.timedelta(days=1)).replace(hour=9, minute=0)
        t("publish-schedule-at").fill(tomorrow.strftime("%Y-%m-%dT%H:%M"))
        t("publish-schedule-save").click()
        confirm = t("schedule-confirm")
        expect(confirm).to_be_visible()
        expect(confirm.get_by_test_id("confirm-account-linkedin")).to_contain_text(ZERNIO_PAGE)
        expect(confirm.get_by_test_id("publish-confirm-text")).to_contain_text("3 lessons from our first year")
        expect(confirm.get_by_test_id("publish-confirm-filenames")).to_contain_text(".png")
        expect(confirm.get_by_test_id("schedule-confirm-when")).to_contain_text("9:00")
        shoot("schedule-confirm", None)
        confirm.get_by_test_id("schedule-confirm-go").click()
        handed = t("publication-handed-over")
        expect(handed).to_be_visible(timeout=30_000)
        expect(handed).to_contain_text("Scheduled with Zernio for")
        expect(handed).to_contain_text("goes out even if content0 is down")
        state = api(server, f"/api/posts/{ids['post']}/publishing")
        linkedin = next(item for item in state["publications"] if item["channel"] == "linkedin")
        assert linkedin["handed_over"] and linkedin["service"] == "zernio", linkedin
        ids["publication"] = linkedin["id"]
        posts = json.load(urllib.request.urlopen(f"{fake}/_fake/requests", timeout=10))["posts"]  # noqa: S310
        assert any(item["status"] == "scheduled" for item in posts), "the fake Zernio holds no scheduled post"
        shoot("post-handed-over", f"/posts/{ids['post']}#pack",
              lambda: expect(phone.get_by_test_id("publication-handed-over")).to_be_visible(timeout=20_000))

    def calendar() -> None:
        page.goto(base + "/calendar?view=month")
        chip = t(f"calendar-upcoming-{ids['publication']}")
        try:
            expect(chip).to_be_visible(timeout=8_000)
        except AssertionError:
            t("calendar-next").click()                            # tomorrow is in the next month
            expect(chip).to_be_visible()
        expect(chip).to_have_attribute("data-handed-over", "true")
        expect(chip).to_have_attribute("href", f"/posts/{ids['post']}")
        shoot("calendar", None)

    def edit_while_zernio_fails() -> None:
        """A237: the old version cannot be removed: the post and the Calendar say so, until a new one replaced it."""
        def caption(text: str) -> None:
            answer = page.request.put(f"{base}/api/posts/{ids['post']}/captions/linkedin", data={"text": text})
            assert answer.ok, answer.text()

        post_json(f"{fake}/_fake/fail-next", {"method": "DELETE", "status": 503})
        caption(ZERNIO_CAPTION + "\nOne line more.")
        page.goto(base + f"/posts/{ids['post']}")
        expect(t("publication-notices")).to_contain_text("still on Zernio's schedule")
        shoot("old-version-still-there", None)
        page.goto(base + "/calendar?view=month")
        expect(t("lineup-problems")).to_contain_text("still on Zernio's schedule")
        shoot("calendar-problem", None)
        caption(ZERNIO_CAPTION)
        page.goto(base + f"/posts/{ids['post']}")
        t("schedule-draft-next").click()
        t("schedule-draft-go").click()
        expect(t("publication-handed-over")).to_be_visible(timeout=30_000)
        expect(t("publication-notices")).to_have_count(0)
        held = json.load(urllib.request.urlopen(f"{fake}/_fake/requests", timeout=10))["posts"]  # noqa: S310
        assert [item["status"] for item in held] == ["scheduled"], held
        page.goto(base + "/calendar")                             # the next step opens the post afresh

    def publish_due() -> None:
        hook = api(server, f"/api/posting-service?brand_id={ids['brand']}")["webhook_url"]
        assert hook and "/hooks/zernio/" in hook, hook
        result = post_json(f"{fake}/_fake/publish-due", {"ahead_days": 2, "hook_url": hook, "secret": ZERNIO_SECRET})
        assert result["published"], f"the fake published nothing: {result}"
        assert all(200 <= status < 300 for status in result["webhook_status"]), result
        page.goto(base + f"/posts/{ids['post']}#pack")
        expect(t("publish-status-linkedin")).to_have_attribute("data-status", "published", timeout=20_000)
        link = t("publish-link-linkedin")
        expect(link).to_have_attribute("href", re.compile(r"^https://www\.linkedin\.com/feed/update/urn:li:share:"))
        shoot("post-published", f"/posts/{ids['post']}#pack")

    def properties() -> None:
        page.goto(base + "/properties")
        rows = page.locator("[data-testid=property-row][data-kind=linkedin]")
        expect(rows).to_have_count(1, timeout=20_000)          # picking the page on Connections added it
        row = rows.first
        row.get_by_test_id("property-open").click()
        # A230: a post scheduled in Zernio's own screens, not by content0: Read from Zernio brings it too
        post_json(f"{fake}/_fake/schedule-external", {"text": "Webinar on Thursday: robots for small warehouses.\n"
                                                              "Sign up on our page.", "days_ahead": 2})
        button = row.get_by_test_id("property-read-service")
        expect(button).to_be_visible()
        button.click()
        expect(t("toast").filter(has_text="new,").last).to_be_visible(timeout=30_000)
        items = t("item-list").get_by_test_id("item-row")
        expect(items).to_have_count(4, timeout=20_000)              # the page's 3 posts and the one content0 made
        expect(t("item-list")).to_contain_text("Robots that sort parcels")
        expect(t("item-list")).to_contain_text("We are hiring two field engineers")
        expect(t("item-list")).to_contain_text("Five lessons from a year")
        expect(t("item-list").get_by_test_id("item-metrics").first).to_contain_text("impressions")
        expect(t("item-list")).to_contain_text("from Zernio")
        shoot("properties", page.url.replace(base, ""))

    def calendar_pages() -> None:
        """A230: the page's posts read from Zernio are on the Calendar on their day, with numbers and a detail;
        content0's own published post is shown once (as content0's); the Zernio-scheduled post is read-only."""
        today = dt.date.today()
        start, end = (today - dt.timedelta(days=40)).isoformat(), (today + dt.timedelta(days=10)).isoformat()
        entries = api(server, f"/api/calendar/entries?brand_id={ids['brand']}&from={start}&to={end}")
        service = [entry for entry in entries["published"] if not entry.get("post_id")]
        own = [entry for entry in entries["published"] if entry.get("post_id")]
        assert len(service) == 3, entries["published"]
        assert [entry["post_id"] for entry in own] == [ids["post"]], own
        assert len(entries["scheduled_external"]) == 1, entries["scheduled_external"]
        parcels = next(entry for entry in service if entry["text"].startswith("Robots that sort parcels"))
        page.goto(base + f"/calendar?view=month&date={parcels['local_date']}")
        chip = page.locator(f"[data-testid=calendar-published][data-entry-id='{parcels['id']}']")
        expect(chip).to_be_visible()
        expect(chip).to_have_attribute("data-date", parcels["local_date"])
        expect(chip).to_have_attribute("data-own", "false")
        expect(chip.get_by_test_id("calendar-published-numbers")).to_contain_text("39 impr")
        own_date = own[0]["local_date"]
        page.goto(base + f"/calendar?view=week&date={own_date}")
        mine = page.locator(f"[data-testid=calendar-published][data-entry-id='{own[0]['id']}']")
        expect(mine).to_have_count(1)                                   # once, as content0's own post
        expect(mine).to_have_attribute("data-own", "true")
        page.goto(base + f"/calendar?view=month&date={parcels['local_date']}")
        chip.click()
        dialog = t("published-dialog")
        expect(dialog).to_be_visible()
        expect(t("published-text")).to_contain_text("Here is how the pilot went.")
        expect(t("published-numbers")).to_contain_text("39 impressions")
        expect(t("published-numbers")).to_contain_text("3 reactions")
        expect(t("published-numbers")).to_contain_text("2 clicks")
        expect(t("published-open")).to_have_attribute("href", parcels["url"])
        expect(t("published-open")).to_contain_text("Open on LinkedIn")
        shoot("calendar-published", f"/calendar?view=month&date={parcels['local_date']}",
              lambda: expect(phone.locator(f"[data-testid=calendar-published][data-entry-id='{parcels['id']}']"))
              .to_be_visible())
        t("published-reuse").click()
        page.wait_for_url(re.compile(r"/properties\?"))
        picked = page.locator(f"[data-testid=item-row][data-item-id='{parcels['item_id']}']")
        expect(picked).to_have_attribute("data-picked", "true")
        expect(picked.get_by_test_id("item-repurpose")).to_be_visible()
        later = entries["scheduled_external"][0]
        page.goto(base + f"/calendar?view=week&date={later['local_date']}")
        external = page.locator(f"[data-testid=calendar-scheduled-external][data-entry-id='{later['id']}']")
        expect(external).to_be_visible()
        expect(external).to_contain_text("Scheduled in Zernio")
        external.click()
        expect(t("scheduled-external-dialog")).to_be_visible()
        expect(t("scheduled-external-text")).to_contain_text("Sign up on our page.")
        shoot("calendar-scheduled-external", f"/calendar?view=week&date={later['local_date']}",
              lambda: expect(phone.locator(f"[data-testid=calendar-scheduled-external][data-entry-id='{later['id']}']"))
              .to_be_visible())
        page.keyboard.press("Escape")

    chain(run, [(f"zernio ({tag}): a brand from defaults", brand),
                (f"zernio ({tag}): Connections: a bad key is refused, zk_test_key connects", connect_key),
                (f"zernio ({tag}): pick Acme Robotics for LinkedIn; the personal profile is not selectable", pick_page),
                (f"zernio ({tag}): upload and approve a LinkedIn post", approved_post),
                (f"zernio ({tag}): schedule for tomorrow with the confirm step; handed to Zernio", schedule),
                (f"zernio ({tag}): the Calendar shows it, marked Zernio", calendar),
                (f"zernio ({tag}): an edit Zernio does not follow is said, then replaced", edit_while_zernio_fails),
                (f"zernio ({tag}): Zernio publishes it; the signed webhook marks it published", publish_due),
                (f"zernio ({tag}): Properties: Read from Zernio lists the page's posts with numbers", properties),
                (f"zernio ({tag}): Calendar: the page's posts as Published chips, the Zernio-scheduled one read-only",
                 calendar_pages)])


def run_zernio(out: Path, tag: str) -> int:
    run = Run(out)
    expect.set_options(timeout=15_000)
    print(f"ui_smoke: journey zernio; screenshots in {SCREENS} and {out}", flush=True)
    fake_process, fake_port = start_fake()
    try:
        env = {**NO_ZERNIO, "CONTENT0_LOG_LEVEL": "INFO", "CONTENT0_CREATE_ENABLED": "true",
               "CONTENT0_PUBLISHER": "zernio",
               "CONTENT0_PERFORMANCE_SOURCE": "zernio",
               "CONTENT0_ZERNIO_API_BASE": f"http://127.0.0.1:{fake_port}/api/v1",
               "CONTENT0_ZERNIO_WEBHOOK_SECRET": ZERNIO_SECRET}
        with running_server(env) as server:
            print(f"ui_smoke: server on {server.base_url}; fake Zernio on {fake_port}", flush=True)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel="chrome", headless=True)
                try:
                    context = browser.new_context(viewport=DESKTOP, timezone_id=ZONE)
                    page = context.new_page()
                    run.watch(page, "desktop")
                    phone = context.new_page()
                    phone.set_viewport_size(PHONE)
                    run.watch(phone, "phone")
                    try:
                        zernio_journey(run, server, page, phone, fake_port, tag)
                    except Exception as error:  # noqa: BLE001 - reported below; the run fails
                        run.problems.append(f"THE JOURNEY STOPPED: {str(error)[:800]}")
                    context.close()
                finally:
                    browser.close()
            calls = json.load(urllib.request.urlopen(f"http://127.0.0.1:{fake_port}/_fake/requests",  # noqa: S310
                                                     timeout=10))["requests"]
            print(f"ui_smoke: the fake Zernio saw {len(calls)} requests", flush=True)
            return finish(run, out, server)
    finally:
        stop(fake_process)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="The browser journeys with the real LLM.")
    parser.add_argument("out", nargs="?", help="screenshot directory (a temporary one by default)")
    parser.add_argument("--journey", choices=JOURNEYS, default="phase1",
                        help="phase1 (the default), phase2 (sets up its own brand first), quickstart (the quick "
                             "start and Start with defaults, on brands of their own), phase3, phase4 (the founder's "
                             "week, counted), zernio (posting through the fake Zernio), figma (premade posts from the "
                             "fake Figma, scheduled) or all (every one but zernio and figma, in order)")
    parser.add_argument("--tag", default="after", help="phase4, zernio: screenshot tag in data/screens (before, after)")
    return parser.parse_args(argv)


def main() -> int:  # noqa: C901, PLR0912, PLR0915
    args = parse_args(sys.argv[1:])
    out = Path(args.out).resolve() if args.out else Path(tempfile.mkdtemp(prefix="content0-ui-smoke-"))
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.png"):
        stale.unlink()
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        print("ui_smoke: frontend/dist is missing; run `ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build`")
        return 2
    if args.journey == "zernio":                    # no LLM; its own fake Zernio and server settings
        return run_zernio(out, args.tag)
    if args.journey == "figma":                     # no LLM either
        from tests.e2e.figma_journey import run_figma

        return run_figma(out)
    run = Run(out)
    expect.set_options(timeout=15_000)
    print(f"ui_smoke: journey {args.journey}; screenshots in {out}", flush=True)
    with running_server({**NO_ZERNIO, "CONTENT0_LOG_LEVEL": "INFO", "CONTENT0_CREATE_ENABLED": "true"}) as server:
        session = api(server, "/api/session")
        if not session["llm_configured"]:
            print("ui_smoke: CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL must be set in .env")
            return 2
        print(f"ui_smoke: server on {server.base_url} (throwaway database and files in {server.workdir})", flush=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                context = browser.new_context(viewport=DESKTOP, timezone_id=ZONE,
                                              permissions=["clipboard-read", "clipboard-write"])
                page = context.new_page()
                run.watch(page, "desktop")
                ids: dict[str, str] = {}
                phase2_ran = False
                if args.journey == "phase3":
                    print("ui_smoke: phase 3", flush=True)
                    phone = context.new_page()
                    phone.set_viewport_size(PHONE)
                    run.watch(phone, "phone")
                    try:
                        phase3_journey(run, server, page, phone)
                    except Exception as error:  # noqa: BLE001 - reported below; the run fails
                        run.problems.append(f"THE JOURNEY STOPPED: {str(error)[:800]}")
                    context.close()
                    return finish(run, out, server)
                if args.journey == "phase4":
                    print("ui_smoke: phase 4", flush=True)
                    phone = context.new_page()
                    phone.set_viewport_size(PHONE)
                    run.watch(phone, "phone")
                    try:
                        phase4_journey(run, server, page, phone, args.tag)
                    except Exception as error:  # noqa: BLE001 - reported below; the run fails
                        run.problems.append(f"THE JOURNEY STOPPED: {str(error)[:800]}")
                    context.close()
                    return finish(run, out, server)
                if args.journey == "quickstart":
                    print("ui_smoke: quick start", flush=True)
                    phone = context.new_page()
                    phone.set_viewport_size(PHONE)
                    run.watch(phone, "phone")
                    try:
                        quickstart_journey(run, server, page, phone)
                    except Exception as error:  # noqa: BLE001 - reported below; the run fails
                        run.problems.append(f"THE JOURNEY STOPPED: {str(error)[:800]}")
                    context.close()
                    return finish(run, out, server)
                try:
                    if args.journey in ("phase1", "all"):
                        print("ui_smoke: phase 1", flush=True)
                        ids = journey(run, server, page)
                    else:
                        print("ui_smoke: phase 2 needs a brand: the wizard first", flush=True)
                        set_up_brand(run, server, page, ids)
                    if args.journey in ("phase2", "all"):
                        print("ui_smoke: phase 2", flush=True)
                        if page.is_closed():                 # phase1's page crashed: phase2 gets its own
                            run.problems.append("the desktop page closed during phase 1; phase 2 opened a new one")
                            page = context.new_page()
                            run.watch(page, "desktop")
                        phase2_ran = True
                        phase2_journey(run, server, page, ids)
                except Exception as error:  # noqa: BLE001 - reported below; the run fails
                    run.problems.append(f"THE JOURNEY STOPPED: {str(error)[:800]}")
                    run.not_run.append("everything after the step that stopped the journey")
                    try:
                        run.shot(page, "stopped-here")
                    except Exception:  # noqa: BLE001
                        pass
                if not ids.get("brand"):
                    match = re.search(r"/(?:setup|brands)/(br_\w+)", page.url)
                    ids = {"brand": match.group(1)} if match else {}
                phone = context.new_page()
                phone.set_viewport_size(PHONE)
                run.watch(phone, "phone")
                phone_pass(run, server, phone, ids)
                if phase2_ran and ids.get("brand"):
                    phase2_phone_pass(run, server, phone, ids)
                if args.journey == "all":
                    print("ui_smoke: quick start", flush=True)
                    if page.is_closed():
                        page = context.new_page()
                        run.watch(page, "desktop")
                    try:
                        quickstart_journey(run, server, page, phone)
                    except Exception as error:  # noqa: BLE001 - reported below; the run fails
                        run.problems.append(f"THE QUICK-START JOURNEY STOPPED: {str(error)[:800]}")
                    print("ui_smoke: phase 3", flush=True)
                    try:
                        phase3_journey(run, server, page, phone)
                    except Exception as error:  # noqa: BLE001 - reported below; the run fails
                        run.problems.append(f"THE PHASE 3 JOURNEY STOPPED: {str(error)[:800]}")
                    print("ui_smoke: phase 4", flush=True)
                    try:
                        phase4_journey(run, server, page, phone, args.tag)
                    except Exception as error:  # noqa: BLE001 - reported below; the run fails
                        run.problems.append(f"THE PHASE 4 JOURNEY STOPPED: {str(error)[:800]}")
                context.close()
            finally:
                browser.close()
        return finish(run, out, server)


def finish(run: Run, out: Path, server: Server) -> int:
    """Save the server log on a problem, print the summary and return the exit code."""
    if run.problems:
        log = server.log()
        (out / "server.log").write_text(log, encoding="utf-8")     # the server's workdir is removed
        errors = [line for line in log.splitlines() if '"level": "error"' in line or "Traceback" in line]
        if errors:
            print("server log (errors):\n" + "\n".join(errors[-15:]))

    print()
    print(f"steps passed: {len(run.steps)}")
    for line in run.not_run:
        print(f"not run: {line}")
    if run.problems:
        print(f"PROBLEMS: {len(run.problems)}")
        for problem in run.problems:
            print(f" ! {problem}")
        print(f"ui_smoke FAILED (screenshots in {out})")
        return 1
    print("JS console errors: none · page errors: none · dialogs: none · horizontal overflow at 390 px: none")
    print(f"ui_smoke PASSED (screenshots in {out})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
