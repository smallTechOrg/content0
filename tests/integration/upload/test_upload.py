"""P4-U: content made elsewhere becomes a post in the same review -> approval -> slot -> pack -> publish flow."""

from __future__ import annotations

import datetime as dt
import io
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from content0.render.export import build_pdf
from tests.unit.posts.helpers import make_brand

CAPTION = "58% of studios filled more classes with online booking. Try it this week. #Studios #Booking"


def png(width: int, height: int, colour: str = "#336699") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(out, format="PNG")
    return out.getvalue()


def jpeg(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "#aa5500").save(out, format="JPEG")
    return out.getvalue()


def upload(api, brand_id: str, files: list[tuple[str, bytes, str]], **fields):
    data = {"brand_id": brand_id, "caption": CAPTION, **fields}
    return api.post("/api/posts/upload", data=data, files=[("files", item) for item in files])


def approve(api, post_id: str) -> dict:
    assert api.post(f"/api/posts/{post_id}/status", json={"status": "in_review"}).status_code == 200
    response = api.post(f"/api/posts/{post_id}/status", json={"status": "approved"})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def rules(post: dict) -> dict[str, dict]:
    report = post["assets"][0]["renditions"][0]["slides"][0]["preflight"]
    return {result["rule"]: result for result in report["results"]}


def test_an_uploaded_image_goes_through_review_approval_pack_and_publishing(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    original = jpeg(1080, 1920)            # 9:16: fine for LinkedIn, not what X takes

    response = upload(api, brand_id, [("post.jpg", original, "image/jpeg")], channels="linkedin,x",
                      title="Booking survey")

    assert response.status_code == 201, response.text
    post = response.json()["data"]
    assert (post["format"], post["status"], post["title"], post["uploaded"]) == ("image", "draft", "Booking survey",
                                                                               True)
    assert {caption["channel"]: caption["text"] for caption in post["captions"]} == {"linkedin": CAPTION,
                                                                                     "x": CAPTION}
    checks = rules(post)
    assert checks["upload_size"]["status"] == "warn" and "X usually takes 16:9" in checks["upload_size"]["message"]
    assert checks["upload_caption"]["status"] == "pass"
    assert post["preflight"]["passed"] is True                 # warnings only: nothing blocks approval
    assert jobs.of("render_post") == [] and jobs.of("produce_post") == []        # nothing is rendered

    assert approve(api, post["id"])["status"] == "approved"
    pack = api.get(f"/api/posts/{post['id']}/pack").json()["data"]
    linkedin = pack["channels"][0]
    assert linkedin["caption"] == CAPTION and linkedin["hashtags"] == ["#Studios", "#Booking"]
    assert [(f["name"], f["role"]) for f in linkedin["files"]] == [("image.png", "image")]
    stored = Image.open(io.BytesIO(api.get(linkedin["files"][0]["file"]["url"]).content))
    assert stored.size == (1080, 1920) and stored.format == "PNG"
    done = api.post(f"/api/posts/{post['id']}/publications/linkedin/published",
                    json={"url": "https://www.linkedin.com/feed/update/1"})
    assert done.status_code == 200


def test_dropping_files_on_a_calendar_slot_links_the_post_and_approval_schedules_it(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    at = utc_now() + dt.timedelta(days=2)
    with tenant_session(alpha) as session:
        slot = models.CalendarSlot(brand_id=brand_id, starts_at=at, channel="instagram")
        session.add(slot)
        session.flush()
        slot_id = slot.id
    api = client_as(alpha)

    post = upload(api, brand_id, [("a.png", png(1080, 1080), "image/png")], slot_id=slot_id).json()["data"]

    assert post["channels"] == ["instagram"] and post["origin"]["slot_id"] == slot_id
    with tenant_session(alpha) as session:
        assert session.get(models.CalendarSlot, slot_id).status == "produced"
    assert approve(api, post["id"])["status"] == "scheduled"
    state = api.get(f"/api/posts/{post['id']}/publishing").json()["data"]
    assert state["publications"][0]["scheduled_at"] == state["suggested_at"]
    again = upload(api, brand_id, [("b.png", png(1080, 1080), "image/png")], slot_id=slot_id)
    assert again.status_code == 409


def test_a_publish_date_given_with_the_upload_schedules_it_on_approval(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    post = upload(api, brand_id, [("a.png", png(1200, 1200), "image/png")], channels="x",
                  publish_at="2030-01-02T09:00:00Z").json()["data"]
    assert approve(api, post["id"])["status"] == "scheduled"
    state = api.get(f"/api/posts/{post['id']}/publishing").json()["data"]
    assert state["publications"][0]["scheduled_at"] == "2030-01-02T09:00:00Z"


def test_several_images_make_a_carousel_with_a_pdf_for_linkedin_and_numbered_slides_for_instagram(
        alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    slides = [(f"slide-{n}.png", png(1080, 1350, colour), "image/png")
              for n, colour in enumerate(("#112233", "#445566", "#778899", "#99aabb", "#ccddee"), start=1)]
    post = upload(api, brand_id, slides, channels="linkedin,instagram,x").json()["data"]
    assert post["format"] == "carousel"
    assert "X takes up to 4 images; this has 5." in rules(post)["upload_slides"]["message"]
    approve(api, post["id"])
    linkedin, instagram, x = api.get(f"/api/posts/{post['id']}/pack").json()["data"]["channels"]
    assert [f["name"] for f in linkedin["files"]][-1] == "carousel.pdf"
    assert [f["name"] for f in instagram["files"]] == [f"slide-{n:02d}.png" for n in range(1, 6)]
    assert "carousel.pdf" not in [f["name"] for f in x["files"]]


def test_a_pdf_alone_is_a_linkedin_document_and_the_pack_carries_only_it(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    document = build_pdf([png(1080, 1350), png(1080, 1350, "#000000"), png(1080, 1350, "#ffffff")])
    post = upload(api, brand_id, [("deck.pdf", document, "application/pdf")],
                  channels="linkedin,instagram").json()["data"]
    assert post["format"] == "carousel"
    assert "Instagram takes images, not a PDF" in rules(post)["upload_slides"]["message"]
    approve(api, post["id"])
    linkedin = api.get(f"/api/posts/{post['id']}/pack").json()["data"]["channels"][0]
    assert [f["name"] for f in linkedin["files"]] == ["carousel.pdf"]
    assert api.get(linkedin["files"][0]["file"]["url"]).content == document


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is needed to make the test video")
def test_an_uploaded_mp4_is_a_video_post_whose_pack_has_the_same_mp4(alpha, wiring, jobs, client_as,
                                                                     tmp_path: Path):
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=1080x1080:rate=10:duration=3", "-pix_fmt", "yuv420p", str(clip)], check=True)
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    post = upload(api, brand_id, [("clip.mp4", clip.read_bytes(), "video/mp4")], channels="linkedin").json()["data"]
    assert post["format"] == "video"
    video = post["assets"][0]["renditions"][0]["video"]
    assert video["motion_source"] == "upload" and 2500 <= video["duration_ms"] <= 3500
    approve(api, post["id"])
    files = api.get(f"/api/posts/{post['id']}/pack").json()["data"]["channels"][0]["files"]
    assert [f["name"] for f in files] == ["video.mp4", "video.gif"]
    assert api.get(files[0]["file"]["url"]).content == clip.read_bytes()


def test_attach_adds_a_slide_and_the_model_and_renderer_never_touch_an_upload(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    post = upload(api, brand_id, [("a.png", png(1080, 1080), "image/png")], channels="linkedin").json()["data"]
    approve(api, post["id"])

    grown = api.post(f"/api/posts/{post['id']}/upload", files=[("files", ("b.png", png(1080, 1080), "image/png"))])

    assert grown.status_code == 200, grown.text
    assert (grown.json()["data"]["format"], grown.json()["data"]["status"]) == ("carousel", "draft")
    asset_id = grown.json()["data"]["assets"][0]["id"]
    assert len(grown.json()["data"]["assets"][0]["renditions"][0]["slides"]) == 2
    for method, path, body in (
            ("post", f"/api/posts/{post['id']}/regenerate", {"direction": {}}),
            ("post", f"/api/posts/{post['id']}/refine", {"target": "asset", "asset_id": asset_id,
                                                          "instruction": "bolder"}),
            ("post", f"/api/posts/{post['id']}/video", None),
            ("post", f"/api/posts/{post['id']}/revisions/1/restore", None)):
        response = getattr(api, method)(path, json=body) if body is not None else getattr(api, method)(path)
        assert response.status_code == 409, (path, response.text)
        assert "uploaded" in response.json()["error"]["message"]
    caption = api.put(f"/api/posts/{post['id']}/captions/linkedin", json={"text": "A better caption"})
    assert caption.status_code == 200                       # the words stay editable


def test_bad_files_and_roles_are_refused_in_plain_words(alpha, make_ctx, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    api = client_as(alpha)
    assert upload(api, brand_id, [("notes.txt", b"hello", "text/plain")], channels="x").status_code == 422
    assert upload(api, brand_id, [("tiny.png", png(100, 100), "image/png")], channels="x").status_code == 422
    assert upload(api, brand_id, [("a.png", png(1080, 1080), "image/png")]).status_code == 422     # no channel
    eleven = [(f"{n}.png", png(1080, 1080), "image/png") for n in range(11)]
    assert upload(api, brand_id, eleven, channels="x").status_code == 422
    viewer = client_as(make_ctx(alpha.tenant, role="viewer", sub="viewer-1"))
    assert upload(viewer, brand_id, [("a.png", png(1080, 1080), "image/png")], channels="x").status_code == 403
    with zipfile.ZipFile(io.BytesIO(), "w"):
        pass
