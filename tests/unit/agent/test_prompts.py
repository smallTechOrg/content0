"""The production prompt files: step tags, placeholders, generality, and the item lines the fake LLM counts."""

from __future__ import annotations

import re
import string

import pytest

from content0.agent import blocks, prompt_loader
from content0.agent.state import Fact, PlanDraft, PostState
from content0.contracts.production import CaptionDraft, Direction, PostRequest
from tests.fakes.fake_llm import FakeLLM
from tests.support.design_fixtures import bundle

PROMPTS = {
    "system": {"brand"},
    "plan": {"direction_rules", "posts"},
    "draft": {"context", "platform_rules", "captions"},
    "review": {"context", "platform_rules", "captions"},
    "design_image": {"visuals", "rules", "posts"},
    "design_carousel": {"facts", "visuals", "rules", "post", "slide_count"},
    "design_video": {"facts", "visuals", "rules", "post", "scene_count"},
    "design_fix": {"facts", "visuals", "rules", "copy", "kind", "spec", "violations", "shape"},
    "motion": {"outline", "intro_ms"},
    "motion_fix": {"outline", "css", "issues", "intro_ms"},
    "refine_caption": {"context", "platform_rules", "instruction", "captions"},
    "refine_design": {"facts", "visuals", "rules", "copy", "kind", "spec", "instruction", "shape"},
}


def _post(**direction: object) -> PostState:
    made = bundle()
    made.design.copy_rules.max_words = 30
    made.design.copy_rules.forbid_question_marks = True
    made.design.copy_rules.forbidden_words = ["synergy"]
    made.profile.tagline = "Build calmly"
    request = PostRequest(post_id="po_1", brand_id=made.brand_id, topic="42% of teams ship faster",
                          channels=["linkedin", "x"], format="image", direction=Direction(**direction))  # type: ignore[arg-type]
    post = PostState(request=request, post_id="po_1", bundle=made,
                     facts=[Fact(ref="K1", title="Survey", text="42% of teams ship faster.")],
                     plan=PlanDraft(key_message="Ship faster", angle="Proof", series_label="Field notes"))
    post.captions = {"linkedin": CaptionDraft(channel="linkedin", text="42% of teams ship faster. #Focus")}
    return post


@pytest.mark.parametrize("name", sorted(PROMPTS))
def test_every_prompt_starts_with_its_step_tag_and_has_exactly_its_placeholders(name: str) -> None:
    text = prompt_loader.load(f"production/{name}")
    assert text.startswith(f"<step:{name}>\n")
    assert prompt_loader.step_of(f"production/{name}") == name
    fields = {field for _, field, _, _ in string.Formatter().parse(text) if field}
    assert fields == PROMPTS[name]
    rendered = prompt_loader.render(f"production/{name}", **dict.fromkeys(PROMPTS[name], "{curly} <b>value</b>"))
    assert "{curly} <b>value</b>" in rendered                    # values are inserted as data, never parsed


def test_a_prompt_name_cannot_leave_the_prompts_folder() -> None:
    with pytest.raises(ValueError):
        prompt_loader.load("../config")


def test_the_quick_instructions_are_the_six_fixed_sentences() -> None:
    quick = prompt_loader.quick_instructions()
    assert set(quick) == {"shorter", "punchier", "proof", "cta", "less_salesy", "story"}
    assert all(len(sentence) > 20 for sentence in quick.values())


def test_the_templates_hold_no_item_lines_of_their_own() -> None:
    """The fake LLM (and a reader) counts ``### `` lines as items: only the listing may contain them."""
    counter = FakeLLM().count_items
    for name in ("draft", "review", "refine_caption", "plan", "design_image"):
        assert counter(prompt_loader.load(f"production/{name}")) == 0, name
    post = _post()
    filled = prompt_loader.render("production/draft", context=blocks.writing_context(post),
                                  platform_rules=blocks.platform_rules(post.bundle, ["linkedin", "x"]),
                                  captions="### CAPTION c1 for X (at most 280 characters)")
    assert counter(filled) == 1


def test_the_rules_block_states_every_limit_code_will_check() -> None:
    post = _post(series_label="Ship log", source="Delivery survey", visual_type="steps")
    rules = blocks.design_rules(post)

    assert "at most 60 characters" in rules and "fit in 3 lines" in rules          # 3 lines of the headline region
    assert "at most 30 words per image" in rules
    assert "No question mark anywhere" in rules
    assert 'Never use these words on the image: "synergy"' in rules
    assert "written the same way with the same unit" in rules
    assert 'code sets it to "Ship log"' in rules
    assert 'source "Delivery survey"' in rules
    assert 'use "steps" for every design' in rules


def test_the_series_label_is_never_the_tagline() -> None:
    post = _post(series_label="Build calmly!")
    assert blocks.series_label_for(post) == "Field notes"        # the direction's label is the tagline: skipped
    post.plan.series_label = "build  calmly"                     # type: ignore[union-attr]
    assert blocks.series_label_for(post) == ""


def test_the_visuals_block_lists_only_what_the_brand_allows_with_its_bounds() -> None:
    made = bundle()
    made.design.visuals.allowed = [entry for entry in made.design.visuals.allowed
                                   if entry.type in ("stat_rows", "quote")]
    text = blocks.visuals_block(made)

    assert "- stat_rows: use when:" in text and "- quote: use when:" in text
    assert "hero_number" not in text and "2 to 3 rows" in text


def test_the_platform_rules_come_from_the_channel_table_and_the_brand_s_hashtag_policy() -> None:
    made = bundle()
    made.profile.hashtags.always = ["#Focus"]
    made.profile.hashtags.max_per_post = 3
    text = blocks.platform_rules(made, ["x", "instagram"])

    assert "- X: at most 280 characters" in text and "aim for 238 or fewer" in text
    assert "- Instagram: at most 2200 characters" in text and "at most 3 hashtags" in text
    assert "LinkedIn" not in text and "#Focus" in text


def test_no_facts_means_the_prompt_forbids_specific_claims_and_the_brand_block_escapes_nothing() -> None:
    assert "state no specific facts, numbers, customers or features" in blocks.facts_block([])
    made = bundle()
    made.profile.voice.do = ["Say <b>less</b>"]
    assert "- Say <b>less</b>" in blocks.brand_block(made)


def test_no_brand_specific_text_lives_in_the_prompt_files() -> None:
    made = bundle()
    for name in PROMPTS:
        text = prompt_loader.load(f"production/{name}")
        assert made.brand_name not in text
        assert not re.search(r"#[0-9a-fA-F]{6}\b", text)
