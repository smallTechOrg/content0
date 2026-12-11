"""Real-browser smoke test of the whole UI flow (uses installed Chrome via Playwright).

Usage: uv run python tests/ui_smoke.py [screenshot_dir]
Starts its own server on a free port with a throwaway database, so it never touches real data.
Needs a configured LLM gateway in .env (it runs the real agent).
"""
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
with socket.socket() as s_:
    s_.bind(("127.0.0.1", 0))
    PORT = s_.getsockname()[1]
BASE = f"http://127.0.0.1:{PORT}"
server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"],
    cwd=ROOT, env={**os.environ, "CONTENT0_DB_PATH": str(Path(tempfile.mkdtemp()) / "ui.db")})
for _ in range(60):
    try:
        urllib.request.urlopen(BASE + "/health", timeout=1)
        break
    except Exception:
        time.sleep(0.25)
else:
    server.kill()
    sys.exit("server did not start")
OUT.mkdir(parents=True, exist_ok=True)
errors = []


def shot(page, name):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
    print("screenshot:", name)


try:
  with sync_playwright() as p:
      browser = p.chromium.launch(channel="chrome", headless=True)
      page = browser.new_page(viewport={"width": 1400, "height": 950})
      page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
      page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))

      page.goto(BASE)
      expect(page.get_by_text("Set up your content agent")).to_be_visible()
      page.fill("#wName", "Northwind Ops")
      page.click("text=Create brand")
      expect(page.locator("#b_voice")).to_be_visible()
      page.fill("#b_voice", "Calm, practical and specific. Short sentences. We talk like an experienced ops engineer, not a marketer.")
      page.fill("#b_audience", "Heads of operations at 50-500 person SaaS companies")
      page.fill("#b_donts", "No 'game-changer', 'revolutionize' or 'unlock'.\nMax one emoji.")
      page.click("#saveBrand")
      expect(page.get_by_text("Brand voice saved")).to_be_visible()

      # visual identity: colors, footer, logo, live preview
      page.fill("[data-hex-for=v_color_primary]", "#0F766E")
      page.fill("[data-hex-for=v_color_accent]", "#FACC15")
      page.fill("#v_footer_text", "northwind.io")
      expect(page.locator("[data-preview=stat]")).to_have_attribute("src", re.compile("0f766e", re.I), timeout=5000)
      page.wait_for_function("[...document.querySelectorAll('[data-preview]')].every(i => i.complete && i.naturalWidth > 0)")
      page.click("#saveVisual")
      expect(page.get_by_text("Visual identity saved")).to_be_visible()
      from PIL import Image as _Im, ImageDraw as _Dr
      import io as _io
      logo = _Im.new("RGBA", (360, 90), (0, 0, 0, 0)); _Dr.Draw(logo).rounded_rectangle([0, 0, 359, 89], 20, fill=(255, 255, 255, 255))
      _Dr.Draw(logo).text((40, 25), "NORTHWIND", fill=(15, 118, 110, 255), font_size=40)
      buf = _io.BytesIO(); logo.save(buf, "PNG")
      page.set_input_files("#logoFile", files=[{"name": "logo.png", "mimeType": "image/png", "buffer": buf.getvalue()}])
      expect(page.get_by_text("Logo uploaded")).to_be_visible()
      expect(page.locator(".logo-box img")).to_be_visible()
      page.wait_for_function("[...document.querySelectorAll('[data-preview]')].every(i => i.complete && i.naturalWidth > 0)")
      page.locator("#visualForm").scroll_into_view_if_needed()
      page.locator("#visualForm").screenshot(path=str(OUT / "0-visual-identity.png"))

      page.fill("#kbTitle", "Product facts")
      page.fill("#kbContent", "Northwind Ops is an incident alerting tool. New in December 2026: a Slack integration that posts "
                              "alerts into the channel where the on-call team already works, with one-click acknowledge. "
                              "Setup takes about 5 minutes. Free for teams up to 5 people; Pro is $12 per user per month.")
      page.click("#kbPaste button")
      expect(page.locator(".doc")).to_have_count(1)
      page.fill("#kbQ", "slack pricing")
      page.click("#kbSearch button")
      expect(page.locator("#kbResults .snippet").first).to_be_visible()
      shot(page, "1-brand")

      page.click("text=Create")
      page.fill("#cBrief", "Announce our new Slack integration: alerts land in the channel where on-call teams already work, with one-click acknowledge.")
      page.select_option("#cGoal", "Product launch")
      page.locator("#cPlatforms .chip", has_text="X thread").click()
      page.select_option("#cVariants", "1")
      expect(page.locator("#cCount")).to_contain_text("3 posts")
      page.click("#cGo")
      # immediate feedback: we land on the campaign page with a live timeline
      expect(page.get_by_text("Agent is working")).to_be_visible(timeout=5000)
      page.wait_for_timeout(1500)
      shot(page, "2-running")
      expect(page.get_by_text("Agent run complete")).to_be_visible(timeout=240_000)
      expect(page.locator("article.post")).to_have_count(3)
      shot(page, "3-done")

      first = page.locator("article.post").first
      first.locator("text=✓ Approve").click()
      expect(first.locator(".status")).to_have_text("approved")
      first = page.locator("article.post").first
      first.locator("text=✨ Refine").click()
      first.locator("[data-quick=shorter]").click()
      expect(page.locator("article.post").first.get_by_text("earlier version")).to_be_visible(timeout=120_000)
      first = page.locator("article.post").first
      first.locator("[data-act=edit]").click()
      first.locator("textarea").fill("Manually edited post for the smoke test.")
      first.locator("[data-act=save-edit]").click()
      expect(page.locator("article.post").first.locator(".post-body")).to_contain_text("Manually edited post for the smoke test.")
      shot(page, "4-refined")

      page.click("text=Content library")
      expect(page.locator("#libBox article.post")).to_have_count(3)
      page.select_option("#fStatus", "approved")
      expect(page.locator("#libBox article.post")).to_have_count(1)
      page.click("text=Campaigns")
      expect(page.locator("#cList .list-item")).to_have_count(1)
      shot(page, "5-campaigns")

      # mobile layout renders without horizontal scroll
      page.set_viewport_size({"width": 390, "height": 844})
      page.click("text=Create")
      overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
      shot(page, "6-mobile")
      browser.close()

finally:
    server.terminate()

print("horizontal overflow on mobile:", overflow)
print("JS errors:", errors or "none")
sys.exit(1 if errors or overflow else 0)
