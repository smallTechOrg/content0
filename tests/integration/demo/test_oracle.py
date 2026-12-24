"""The oracle can say no. One real render is taken and broken in one way at a time: each break is something
the guidelines document forbids, and the oracle must name it. (A checker that never fails proves nothing.)"""

from __future__ import annotations

import copy
import io
from typing import Any

import pytest
from PIL import Image, ImageDraw

from tests.fixtures.smalltech import demo
from tests.integration.demo.conftest import Demo
from tests.support.oracle import Guide, Oracle, count_words

pytestmark = pytest.mark.browser


@pytest.fixture
def render(studio: Demo) -> tuple[Oracle, bytes, dict[str, Any]]:
    """(oracle, PNG, measured page) of the stat-rows sample in light mode at the default size."""
    imported = studio.import_brand()
    detail, _job = studio.produce(imported.brand_id, demo.image_samples()["stat_rows"], channels=["linkedin"],
                                  mode="light")
    picture = demo.shown_pictures(studio.client, detail)[0]
    dom = studio.engine.dom_of(picture.png).model_dump(mode="json")
    assert studio.oracle.problems(picture.png, dom) == []
    return studio.oracle, picture.png, dom


def layer(dom: dict[str, Any], part: str) -> dict[str, Any]:
    return next(item for item in dom["texts"] if item["part"] == part)


def repaint(png: bytes, box: tuple[int, int, int, int], colour: str) -> bytes:
    image = Image.open(io.BytesIO(png)).convert("RGB")
    ImageDraw.Draw(image).rectangle(box, fill=colour)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def test_the_oracle_reads_the_document_itself() -> None:
    guide = Guide.read(demo.GUIDELINES)
    assert guide.named["Gold Master"] == "#C9903C" and len(guide.named) == 6 and len(guide.colours) == 13
    assert guide.modes == {"dark": ("#23201D", "#F5F4F0"), "light": ("#F5F4F0", "#23201D")}
    assert guide.sizes["LinkedIn portrait"] == (1080, 1350) and guide.sizes["X"] == (1600, 900)
    assert guide.sizes["LinkedIn landscape"] == (1200, 627) and guide.sizes["Instagram story"] == (1080, 1920)
    assert (guide.margin, guide.font, guide.max_words, guide.headline_max_lines) == (48, "Montserrat", 35, 3)
    assert guide.footer_prefix == "Source:"
    assert count_words("68% of teams ship faster, in 2026.") == 7 and count_words("") == 0
    assert count_words("A well-known 1,200-team survey · it's done") == 6


def test_a_wrong_font_or_a_font_that_did_not_load_is_named(render: tuple[Oracle, bytes, dict[str, Any]]) -> None:
    oracle, png, dom = render
    other = copy.deepcopy(dom)
    layer(other, "footer")["font_family"] = "Arial"
    assert any("Arial, not Montserrat" in problem for problem in oracle.problems(png, other))
    unloaded = copy.deepcopy(dom)
    layer(unloaded, "headline")["font_loaded"] = False
    assert any("Montserrat did not load" in problem for problem in oracle.problems(png, unloaded))


def test_a_colour_the_document_does_not_list_is_named_in_the_page_and_in_the_pixels(
        render: tuple[Oracle, bytes, dict[str, Any]]) -> None:
    oracle, png, dom = render
    tinted = copy.deepcopy(dom)
    layer(tinted, "headline")["highlight_runs"][0]["color"] = "#FF0000"
    assert any("uses #FF0000" in problem for problem in oracle.problems(png, tinted))
    stroke = copy.deepcopy(dom)
    next(shape for shape in stroke["shapes"] if shape["stroke"])["stroke"] = "#00FF00"
    assert any("uses #00FF00" in problem for problem in oracle.problems(png, stroke))

    painted = repaint(png, (300, 1100, 700, 1200), "#3366FF")               # a block the page report knows nothing of
    assert any("the PNG shows #3366FF" in problem for problem in oracle.problems(painted, dom))
    near = repaint(png, (300, 1100, 700, 1200), "#F4F4EF")                  # one level off the ground: tolerated
    assert oracle.problems(near, dom) == []
    # the logo box is not judged: the logo has colours of its own
    logo = dom["images"][0]["box"]
    inside = (int(logo["x"]) + 2, int(logo["y"]) + 2, int(logo["x"] + logo["w"]) - 2, int(logo["y"] + logo["h"]) - 2)
    assert oracle.problems(repaint(png, inside, "#3366FF"), dom) == []

    wrong_ground = copy.deepcopy(dom)
    wrong_ground["background"] = "#C9903C"                                  # listed, but the ground of no mode
    problems = oracle.problems(png, wrong_ground)
    assert any("the ground of neither mode" in problem for problem in problems)
    assert any("most common colour of the PNG is not the ground" in problem for problem in problems)
    reversed_ink = copy.deepcopy(dom)
    layer(reversed_ink, "headline")["color"] = "#F5F4F0"
    assert any("light mode sets text in #23201D" in problem for problem in oracle.problems(png, reversed_ink))


def test_anything_closer_than_the_safe_margin_is_named(render: tuple[Oracle, bytes, dict[str, Any]]) -> None:
    oracle, png, dom = render
    for kind, pick in (("text", lambda d: layer(d, "footer")), ("logo", lambda d: d["images"][0]),
                       ("shape", lambda d: next(s for s in d["shapes"] if s["part"] == "rule"))):
        moved = copy.deepcopy(dom)
        box = pick(moved)["box"]
        box["x"] = moved["width"] - box["w"] - 47                           # one pixel into the margin
        problems = oracle.problems(png, moved)
        assert any(problem.startswith(f"the {kind} ") and "47.0 px from the edge" in problem
                   for problem in problems), problems
    exact = copy.deepcopy(dom)
    layer(exact, "headline")["box"]["x"] = 48                               # exactly on the margin is inside
    assert oracle.problems(png, exact) == []


def test_a_broken_anatomy_is_named(render: tuple[Oracle, bytes, dict[str, Any]]) -> None:
    oracle, png, dom = render

    def problems_after(change: Any) -> list[str]:
        changed = copy.deepcopy(dom)
        change(changed)
        return oracle.problems(png, changed)

    def swap(changed: dict[str, Any]) -> None:                              # the label above the logo
        layer(changed, "series_label")["box"]["y"], changed["images"][0]["box"]["y"] = 48, 130

    assert any("logo is not above the series label" in problem for problem in problems_after(swap))
    assert any("headline is not above the hero visual" in problem for problem in problems_after(
        lambda changed: layer(changed, "headline")["box"].update(y=700)))
    assert any("0 logo layers" in problem for problem in problems_after(lambda changed: changed["images"].clear()))
    assert any("0 footer layers" in problem for problem in problems_after(
        lambda changed: changed["texts"].remove(layer(changed, "footer"))))
    assert any("2 hero visual layers" in problem for problem in problems_after(
        lambda changed: changed["shapes"].append(
            copy.deepcopy(next(s for s in changed["shapes"] if s["part"] == "hero_visual")))))
    assert any("logo is not centred" in problem for problem in problems_after(
        lambda changed: changed["images"][0]["box"].update(x=48)))
    assert any("footer is not centred" in problem for problem in problems_after(
        lambda changed: layer(changed, "footer")["box"].update(x=60)))
    assert any("headline does not start at the left edge" in problem for problem in problems_after(
        lambda changed: layer(changed, "headline")["box"].update(x=86, w=900)))
    assert any('must start with "Source:"' in problem for problem in problems_after(
        lambda changed: layer(changed, "footer").update(text="Data: 420 enterprises")))


def test_copy_the_document_forbids_is_named(render: tuple[Oracle, bytes, dict[str, Any]]) -> None:
    oracle, png, dom = render
    asked = copy.deepcopy(dom)
    layer(asked, "headline")["text"] = "Where do teams use AI today?"
    assert any("has a question mark" in problem for problem in oracle.problems(png, asked))
    wordy = copy.deepcopy(dom)
    next(item for item in wordy["texts"] if item["text_role"] == "caption")["text"] = " ".join(["word"] * 30)
    assert any("words (at most 35)" in problem for problem in oracle.problems(png, wordy))
    tall = copy.deepcopy(dom)
    layer(tall, "headline")["lines"] = 4
    assert any("over 4 lines (at most 3)" in problem for problem in oracle.problems(png, tall))


def test_a_size_the_document_does_not_list_is_named(render: tuple[Oracle, bytes, dict[str, Any]]) -> None:
    oracle, png, dom = render
    image = Image.open(io.BytesIO(png)).convert("RGB").crop((0, 0, 1080, 1349))
    out = io.BytesIO()
    image.save(out, format="PNG")
    problems = oracle.problems(out.getvalue(), dom)
    assert any("1080×1349, which is none of the listed platform sizes" in problem for problem in problems)
    with pytest.raises(AssertionError, match="does not follow the guidelines document"):
        oracle.assert_follows(out.getvalue(), dom, "cropped")
