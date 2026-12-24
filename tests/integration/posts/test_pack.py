"""The ready-to-post pack: GET /api/posts/{id}/pack and /pack.zip over posts inserted as rows and files."""

from __future__ import annotations

import io
import zipfile

from sqlalchemy import select

from content0.db import models
from content0.db.session import tenant_session
from content0.posts import pack as pack_service
from tests.unit.posts.helpers import make_brand, running_job, seed_post

NOT_APPROVED = "Approve this post to get its ready-to-post pack."
CAPTIONS = {"linkedin": "Ship faster.\n\nFewer meetings, more focus. #DevTools #AI #devtools",
            "x": "Ship faster. <b>42%</b> of teams did. #AI"}


def _zip(response) -> zipfile.ZipFile:
    assert response.status_code == 200, response.text
    return zipfile.ZipFile(io.BytesIO(response.content))


def test_the_pack_of_an_approved_image_post_lists_each_channel_with_its_caption_and_png(alpha, wiring, jobs,
                                                                                       client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", captions=CAPTIONS, options=2)
    api = client_as(alpha)

    response = api.get(f"/api/posts/{seeded.id}/pack")

    assert response.status_code == 200, response.text
    pack = response.json()["data"]
    assert pack["post_id"] == seeded.id and pack["title"] == "Fewer meetings"
    assert (pack["format"], pack["status"], pack["revision"]) == ("image", "approved", 1)
    assert pack["approved_by"] == alpha.actor.sub and pack["approved_at"].endswith("Z")
    assert pack["zip_url"] == f"/api/posts/{seeded.id}/pack.zip"
    linkedin, x = pack["channels"]
    assert (linkedin["channel"], linkedin["label"]) == ("linkedin", "LinkedIn company page")
    assert linkedin["caption"] == CAPTIONS["linkedin"]
    assert linkedin["hashtags"] == ["#DevTools", "#AI"]
    assert (linkedin["chars"], linkedin["limit"]) == (len(CAPTIONS["linkedin"]), 3000)
    assert (linkedin["size_key"], linkedin["width"], linkedin["height"]) == ("portrait", 1080, 1350)
    assert linkedin["notes"] == []
    assert linkedin["zip_url"] == f"/api/posts/{seeded.id}/pack.zip?channel=linkedin"
    assert (x["channel"], x["label"], x["caption"], x["hashtags"]) == ("x", "X", CAPTIONS["x"], ["#AI"])
    assert (x["size_key"], x["width"], x["height"], x["limit"]) == ("wide", 1600, 900, 280)
    for channel, size_key in ((linkedin, "portrait"), (x, "wide")):
        assert [(f["name"], f["role"], f["index"]) for f in channel["files"]] == [("image.png", "image", 1)]
        file = channel["files"][0]["file"]
        assert file["mime"] == "image/png" and file["url"] == f"/api/files/{file['id']}"
        downloaded = api.get(file["url"] + "?download=1")
        assert downloaded.content == seeded.files[(seeded.asset_id, size_key, 0)]   # the selected option's bytes
        assert "attachment" in downloaded.headers["content-disposition"]


def test_the_pack_follows_the_selected_option(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", options=2)
    with tenant_session(alpha) as session:
        for asset in session.scalars(select(models.Asset)).all():
            asset.selected = asset.id == seeded.asset_ids[1]
    api = client_as(alpha)

    file = api.get(f"/api/posts/{seeded.id}/pack").json()["data"]["channels"][0]["files"][0]["file"]

    assert api.get(file["url"]).content == seeded.files[(seeded.asset_ids[1], "portrait", 0)]


def test_the_pack_of_a_carousel_has_every_slide_the_pdf_for_linkedin_only_and_the_x_note(alpha, wiring, jobs,
                                                                                        client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, kind="carousel", slides=7, status="approved",
                       channels=("x", "linkedin", "instagram"))
    api = client_as(alpha)

    pack = api.get(f"/api/posts/{seeded.id}/pack").json()["data"]

    assert pack["format"] == "carousel"
    assert [c["channel"] for c in pack["channels"]] == ["x", "linkedin", "instagram"]   # the post's channel order
    x, linkedin, instagram = pack["channels"]
    slide_names = [f"slide-{n:02d}.png" for n in range(1, 8)]
    assert [f["name"] for f in x["files"]] == slide_names
    assert [f["name"] for f in instagram["files"]] == slide_names
    assert [f["name"] for f in linkedin["files"]] == [*slide_names, "carousel.pdf"]
    assert [f["index"] for f in linkedin["files"]] == list(range(1, 9))
    assert {f["role"] for f in x["files"]} == {"slide"} and linkedin["files"][-1]["role"] == "document"
    for number, file in enumerate(x["files"]):
        assert api.get(file["file"]["url"]).content == seeded.files[(seeded.asset_id, "wide", number)]
    assert api.get(linkedin["files"][-1]["file"]["url"]).content == seeded.exports[("portrait", "pdf")]
    assert x["notes"] == ["X takes up to 4 images per post; this carousel has 7 slides."]
    assert linkedin["notes"] == ["Post the PDF as a document."]
    assert instagram["notes"] == []


def test_the_pack_of_a_video_has_the_mp4_and_the_gif_for_each_channel(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, kind="video", status="approved", padded=True)
    api = client_as(alpha)

    pack = api.get(f"/api/posts/{seeded.id}/pack").json()["data"]

    assert pack["format"] == "video"
    for channel, size_key in zip(pack["channels"], ("portrait", "wide"), strict=True):
        assert [(f["name"], f["role"], f["index"]) for f in channel["files"]] == [
            ("video.mp4", "video", 1), ("video.gif", "gif", 2)]
        assert api.get(channel["files"][0]["file"]["url"]).content == seeded.exports[(size_key, "mp4")]
        assert api.get(channel["files"][1]["file"]["url"]).content == seeded.exports[(size_key, "gif")]
        assert len(channel["notes"]) == 1 and "one pixel of padding" in channel["notes"][0]


def test_notes_state_the_channel_limits_and_the_override_reason(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    many_tags = "Tags " + " ".join(f"#tag{n}" for n in range(31))
    reason = "Legal confirmed the <source> line."
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("x", "instagram"),
                       captions={"x": "y" * 300, "instagram": many_tags}, override_reason=reason, passed=False)

    x, instagram = client_as(alpha).get(f"/api/posts/{seeded.id}/pack").json()["data"]["channels"]

    assert x["notes"] == ["Shortened to fit X's 280 characters (the approved caption has 300). Check it reads "
                          "well before posting.", f"Approved with a failed check: {reason}"]
    assert instagram["notes"] == ["Instagram allows up to 30 hashtags per post; the pack keeps the first 30 of 31.",
                                  f"Approved with a failed check: {reason}"]
    # A191: the pack's caption is fitted; the approved one is kept beside it
    assert len(x["caption"]) <= 280 and x["caption"].endswith("…") and x["approved_caption"] == "y" * 300
    assert len(instagram["hashtags"]) == 30 and "#tag30" not in instagram["caption"]
    assert instagram["approved_caption"] == many_tags and x["hashtags"] == []


def test_channels_sharing_a_size_get_the_same_file(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved", channels=("linkedin", "instagram"),
                       sizes={"instagram": "portrait"})

    linkedin, instagram = client_as(alpha).get(f"/api/posts/{seeded.id}/pack").json()["data"]["channels"]

    assert linkedin["size_key"] == instagram["size_key"] == "portrait"
    assert linkedin["files"][0]["file"]["id"] == instagram["files"][0]["file"]["id"]


def test_the_archive_holds_caption_hashtags_notes_and_every_file_per_channel_folder(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    captions = {"linkedin": CAPTIONS["linkedin"], "x": "No tags here, just words. Ünïcode ✓"}
    seeded = seed_post(alpha, wiring, brand_id, kind="carousel", slides=5, status="approved", captions=captions)
    api = client_as(alpha)
    pack = api.get(f"/api/posts/{seeded.id}/pack").json()["data"]

    response = api.get(pack["zip_url"])

    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == f'attachment; filename="{seeded.id}-pack.zip"'
    assert response.headers["cache-control"] == "no-store"
    archive = _zip(response)
    slides = [f"slide-{n:02d}.png" for n in range(1, 6)]
    assert sorted(archive.namelist()) == sorted(
        [f"linkedin/{name}" for name in ("caption.txt", "hashtags.txt", "notes.txt", *slides, "carousel.pdf")]
        + [f"x/{name}" for name in ("caption.txt", "notes.txt", *slides)])
    assert archive.read("linkedin/caption.txt").decode("utf-8") == captions["linkedin"]
    assert archive.read("x/caption.txt").decode("utf-8") == captions["x"]
    assert archive.read("linkedin/hashtags.txt") == b"#DevTools #AI"
    assert archive.read("linkedin/notes.txt") == b"Post the PDF as a document.\n"
    assert archive.read("x/notes.txt") == b"X takes up to 4 images per post; this carousel has 5 slides.\n"
    for channel in pack["channels"]:
        for file in channel["files"]:
            assert archive.read(f"{channel['channel']}/{file['name']}") == api.get(file["file"]["url"]).content
    assert archive.read("x/slide-03.png") == seeded.files[(seeded.asset_id, "wide", 2)]
    assert archive.read("linkedin/carousel.pdf") == seeded.exports[("portrait", "pdf")]
    assert archive.testzip() is None
    assert api.get(pack["zip_url"]).content == response.content          # nothing random, nothing stored


def test_the_archive_of_one_channel_holds_only_that_folder(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, kind="video", status="approved", captions=CAPTIONS)
    api = client_as(alpha)
    pack = api.get(f"/api/posts/{seeded.id}/pack").json()["data"]

    response = api.get(pack["channels"][1]["zip_url"])

    assert response.headers["content-disposition"] == f'attachment; filename="{seeded.id}-x-pack.zip"'
    archive = _zip(response)
    assert sorted(archive.namelist()) == ["x/caption.txt", "x/hashtags.txt", "x/video.gif", "x/video.mp4"]
    assert archive.read("x/video.mp4") == seeded.exports[("wide", "mp4")]
    assert archive.read("x/hashtags.txt") == b"#AI"


def test_a_channel_the_post_does_not_have_is_a_validation_error(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    api = client_as(alpha)

    for channel in ("instagram", "mastodon", ""):
        response = api.get(f"/api/posts/{seeded.id}/pack.zip?channel={channel}")
        assert response.status_code == 422, channel
        assert response.json()["error"]["code"] == "validation_error"


def test_the_pack_is_refused_until_the_post_is_approved_and_again_after_an_edit(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id)
    api = client_as(alpha)

    def refused() -> None:
        for path in ("pack", "pack.zip", "pack.zip?channel=x"):
            response = api.get(f"/api/posts/{seeded.id}/{path}")
            assert response.status_code == 409, path
            assert response.json()["error"] == {"code": "pack_not_available", "message": NOT_APPROVED}

    refused()                                                               # draft
    api.post(f"/api/posts/{seeded.id}/status", json={"status": "in_review"})
    refused()                                                               # in review
    api.post(f"/api/posts/{seeded.id}/status", json={"status": "approved"})
    assert api.get(f"/api/posts/{seeded.id}/pack").status_code == 200
    api.put(f"/api/posts/{seeded.id}/captions/x", json={"text": "Edited after approval. #New"})
    refused()                                                               # the edit withdrew the approval
    api.post(f"/api/posts/{seeded.id}/status", json={"status": "in_review"})
    api.post(f"/api/posts/{seeded.id}/status", json={"status": "approved"})
    again = api.get(f"/api/posts/{seeded.id}/pack").json()["data"]
    assert again["channels"][1]["caption"] == "Edited after approval. #New"
    assert again["channels"][1]["hashtags"] == ["#New"] and again["revision"] == 6


def test_the_pack_is_refused_while_a_job_runs_or_when_the_selected_visual_failed(alpha, wiring, jobs, client_as):
    brand_id = make_brand(alpha, wiring)
    working = seed_post(alpha, wiring, brand_id, status="approved")
    running_job(alpha, working.id)
    failed = seed_post(alpha, wiring, brand_id, status="approved", asset_status="failed")
    no_visual = seed_post(alpha, wiring, brand_id, status="approved", with_assets=False)
    missing = seed_post(alpha, wiring, brand_id, status="approved")
    with tenant_session(alpha) as session:
        row = session.scalar(select(models.AssetRendition).where(models.AssetRendition.asset_id == missing.asset_id))
        row.png_file_id = "f_gone"
    api = client_as(alpha)

    for seeded, words in ((working, "still working"), (failed, "did not render"), (no_visual, "did not render"),
                          (missing, "missing")):
        for path in ("pack", "pack.zip"):
            response = api.get(f"/api/posts/{seeded.id}/{path}")
            assert response.status_code == 409, (words, path)
            error = response.json()["error"]
            assert error["code"] == "pack_not_available" and words in error["message"]
    assert api.get("/api/posts/po_missing/pack").status_code == 404
    assert api.get("/api/posts/po_missing/pack.zip").status_code == 404


def test_a_viewer_can_read_and_download_the_pack(alpha, wiring, jobs, client_as, make_ctx):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, status="approved")
    viewer = client_as(make_ctx("alpha", "viewer"))

    pack = viewer.get(f"/api/posts/{seeded.id}/pack")

    assert pack.status_code == 200
    file = pack.json()["data"]["channels"][0]["files"][0]["file"]
    assert viewer.get(file["url"] + "?download=1").content == seeded.files[(seeded.asset_id, "portrait", 0)]
    assert _zip(viewer.get(f"/api/posts/{seeded.id}/pack.zip")).namelist()


def test_building_a_pack_stores_nothing(alpha, wiring, jobs):
    brand_id = make_brand(alpha, wiring)
    seeded = seed_post(alpha, wiring, brand_id, kind="carousel", status="approved")

    def counts() -> tuple[int, ...]:
        with tenant_session(alpha) as session:
            return tuple(len(session.scalars(select(model)).all())
                         for model in (models.AssetFile, models.Job, models.PostRevision, models.AuditEvent))

    before = counts()
    pack = pack_service.build_pack(alpha, seeded.id)
    name, data = pack_service.build_pack_zip(alpha, seeded.id, "linkedin", files=wiring.files)

    assert counts() == before
    assert name == f"{seeded.id}-linkedin-pack.zip" and data[:2] == b"PK"
    assert pack.channels[0].files[0].file.id.startswith("f_")
    assert jobs.calls == [] and wiring.llm.calls == []
