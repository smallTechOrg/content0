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

Exits non-zero on any JS console error, page error, ``dialog`` event, failed step, or horizontal overflow at
390 px. Screenshots go to the directory given as the first argument (a temporary one by default). Needs
``CONTENT0_LLM_*`` in ``.env``, a built ``frontend/dist``, Google Chrome, and ffmpeg for the video step.
"""

from __future__ import annotations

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

from scripts.boot_check import Server, running_server  # noqa: E402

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
STUBS = {
    "calendar": ("Calendar", "Coming in phase 2"),
    "review": ("Review", "Coming in phase 2"),
    "properties": ("Properties", "Coming in phase 2"),
    "performance": ("Performance", "Coming in phase 4"),
    "connections": ("Connections", "Coming in phase 3"),
}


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


def journey(run: Run, server: Server, page: Page) -> dict[str, str]:  # noqa: C901, PLR0915 - one long story
    base = server.base_url
    t = page.get_by_test_id
    ids: dict[str, str] = {}

    # ---------------------------------------------------------------- the wizard
    def name_the_brand() -> None:
        page.goto(base + "/")
        page.wait_for_url("**/setup")                       # no brand yet: "/" opens the wizard
        expect(t("dev-mode-badge")).to_contain_text("Developer mode")
        expect(t("llm-banner")).to_have_count(0)            # the gateway is configured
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
        for tab in ("profile", "design", "sources", "fonts", "versions"):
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

    design = api(server, f"/api/brands/{ids['brand']}")["design_system"]
    options_wanted = 2 if int(design["process"]["design_options"]) >= 2 else 1

    # ---------------------------------------------------------------- an image post
    def create(topic: str, fmt: str, channels: list[str], mode: str, **extra: str) -> str:
        t("nav-create").first.click()
        page.wait_for_url("**/create")
        expect(t("create-form")).to_be_visible()
        t("create-topic").fill(topic)
        for channel in ("linkedin", "x", "instagram"):
            t(f"channel-{channel}").set_checked(channel in channels)
        t(f"format-{fmt}").check()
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
        expect(t("pack-mark-published-stub")).to_be_disabled()
        expect(t("pack-mark-published-label")).to_contain_text("Coming in phase 4")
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
    def stubs() -> None:
        for key, (title, phase) in STUBS.items():
            t("sidebar").get_by_test_id(f"nav-{key}").click()
            stub = t("stub-page")
            expect(stub.get_by_role("heading", name=title)).to_be_visible()
            expect(stub.get_by_test_id("stub-phase")).to_have_text(phase)
            run.visited.append(f"/{key}")
        expect(t("connection-google")).to_contain_text("Not connected")
        expect(t("connection-figma")).to_contain_text("Not connected")
        listed = t("connections-list").inner_text().lower()
        assert not any(network in listed for network in ("linkedin", "instagram", "twitter")), listed
        expect(t("publisher-line")).to_contain_text("Publisher: none connected")
        run.shot(page, "stub-connections")

    run.step("the five stub pages show their labels; Connections lists no network", stubs)
    return ids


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
                for tab in ("profile", "design", "sources", "fonts", "versions"):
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
        expect(t("brand-name")).to_be_visible()
        check("/setup")
        if ids.get("brand"):
            phone.goto(f"{server.base_url}/setup/{ids['brand']}")
            for number in range(1, 8):
                t(f"wizard-step-{number}").click()
                check(f"/setup/<brand> step {number}")
            run.shot(phone, "phone-wizard")

    run.step("every visited page at 390 px has no horizontal scroll", pages)
    run.step("the wizard at 390 px has no horizontal scroll", wizard)


def main() -> int:
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="content0-ui-smoke-"))
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.png"):
        stale.unlink()
    if not (REPO_ROOT / "frontend" / "dist" / "index.html").is_file():
        print("ui_smoke: frontend/dist is missing; run `ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build`")
        return 2
    run = Run(out)
    expect.set_options(timeout=15_000)
    print(f"ui_smoke: screenshots in {out}", flush=True)
    with running_server({"CONTENT0_LOG_LEVEL": "INFO"}) as server:
        session = api(server, "/api/session")
        if not session["llm_configured"]:
            print("ui_smoke: CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL must be set in .env")
            return 2
        print(f"ui_smoke: server on {server.base_url} (throwaway database and files in {server.workdir})", flush=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                context = browser.new_context(viewport=DESKTOP, permissions=["clipboard-read", "clipboard-write"])
                page = context.new_page()
                run.watch(page, "desktop")
                ids: dict[str, str] = {}
                try:
                    ids = journey(run, server, page)
                except Exception as error:  # noqa: BLE001 - reported below; the run fails
                    run.problems.append(f"THE JOURNEY STOPPED: {str(error)[:800]}")
                    run.not_run.append("everything after the step that stopped the journey")
                    try:
                        run.shot(page, "stopped-here")
                    except Exception:  # noqa: BLE001
                        pass
                if not ids:
                    match = re.search(r"/(?:setup|brands)/(br_\w+)", page.url)
                    ids = {"brand": match.group(1)} if match else {}
                phone = context.new_page()
                phone.set_viewport_size(PHONE)
                run.watch(phone, "phone")
                phone_pass(run, server, phone, ids)
                context.close()
            finally:
                browser.close()
        if run.problems:
            log = server.log()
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
