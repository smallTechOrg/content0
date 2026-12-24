"""Steps ``rank`` and ``assign`` (code only): pinned ideas always in, no repeated topic, the runner-up kept,
gaps and recent posts weighed, the slot's format respected (agent.md › Weekly planning)."""

from __future__ import annotations

from content0.agent.planning import rank
from content0.contracts.planning import CoverageGap, CoverageMatrix
from tests.unit.planning.helpers import TODAY, cand, info


def _topics(plan: dict[str, rank.Assignment]) -> dict[str, tuple[str | None, str | None]]:
    return {key: (found.chosen.candidate.topic if found.chosen else None,
                  found.alternative.candidate.topic if found.alternative else None) for key, found in plan.items()}


def test_topic_keys_and_one_topic_in_other_words() -> None:
    key = rank.topic_key("How Northwind cut onboarding: 3 weeks -> 4 days!")
    assert key == "how northwind cut onboarding 3 weeks 4 days"
    assert rank.same_topic("Why we publish our roadmap", "why we publish OUR roadmap.")
    assert rank.same_topic("The roadmap we publish and why", "Why we publish the roadmap")      # same content words
    assert not rank.same_topic("Our hiring loop for designers", "Our pricing page for designers")
    assert rank.similarity("", "anything") == 0.0


def test_each_slot_takes_its_best_candidate_and_keeps_the_runner_up_as_its_alternative() -> None:
    slots = [info(1), info(2)]
    pool = [cand("Customer survey numbers that surprised the team", "S1", kind="idea", idea_id="i1", priority="high"),
            cand("What onboarding support taught us", "S1"),
            cand("Retail chain replaced forty spreadsheets", "S2", kind="idea", idea_id="i2", priority="low"),
            cand("Brand kit keeps freelancers aligned", "S2", kind="idea", idea_id="i3", priority="high")]
    plan = rank.assign(slots, pool, matrix=None, recent_topics=[])
    assert _topics(plan) == {
        "S1": ("Customer survey numbers that surprised the team", "What onboarding support taught us"),
        "S2": ("Brand kit keeps freelancers aligned", "Retail chain replaced forty spreadsheets")}
    assert plan["S1"].chosen.score > plan["S1"].alternative.score


def test_no_two_slots_of_the_week_share_a_topic_or_an_idea() -> None:
    slots = [info(1), info(2), info(3)]
    pool = [cand("Why we publish our roadmap in public", "S1", priority="high"),
            cand("Our hiring loop for designers", "S1"),
            cand("Why we publish our roadmap in public!", "S2"),                  # the same topic again
            cand("A day with our support lead", "S2"),
            cand("Northwind onboarding story", "S3", kind="idea", idea_id="i1"),
            cand("Northwind onboarding, told by their lead", "S3", kind="idea", idea_id="i1")]
    plan = rank.assign(slots, pool, matrix=None, recent_topics=[])
    chosen = [found.chosen.candidate for found in plan.values() if found.chosen]
    assert len(chosen) == 3
    pairs = {(candidate.pillar, rank.topic_key(candidate.topic)) for candidate in chosen}
    assert len(pairs) == 3
    assert not any(rank.same_topic(a.topic, b.topic) for index, a in enumerate(chosen) for b in chosen[index + 1:])
    assert plan["S2"].chosen.candidate.topic == "A day with our support lead"
    alternatives = [found.alternative.candidate for found in plan.values() if found.alternative]
    assert all(not any(rank.same_topic(alt.topic, pick.topic) for pick in chosen) for alt in alternatives)
    assert [alt.idea_id for alt in alternatives].count("i1") == 0           # the idea is already on S3


def test_a_pinned_idea_the_model_never_proposed_is_placed_and_displaces_the_weakest_choice() -> None:
    slots = [info(1), info(2)]
    pool = [cand("Strong topic about customer proof", "S1", kind="idea", idea_id="i1", priority="high",
                 freshness=1.0),
            cand("Weak strategy topic about culture", "S2", pillar="People"),
            cand("Launch note: the new approval queue", None, kind="idea", idea_id="pinned", pinned=True,
                 priority="high")]
    plan = rank.assign(slots, pool, matrix=None, recent_topics=[])
    chosen = {key: found.chosen.candidate.idea_id for key, found in plan.items()}
    assert chosen == {"S1": "i1", "S2": "pinned"}
    assert plan["S2"].chosen.score >= rank.PINNED_BONUS
    assert plan["S2"].alternative.candidate.topic == "Weak strategy topic about culture"


def test_a_slot_the_model_did_not_answer_stays_open_unless_a_pinned_idea_needs_it() -> None:
    slots = [info(1), info(2, answered=False)]
    pool = [cand("Topic for the first slot", "S1"), cand("Another topic for the first slot", "S1")]
    plan = rank.assign(slots, pool, matrix=None, recent_topics=[])
    assert plan["S2"].chosen is None and plan["S2"].alternative is None
    assert plan["S1"].chosen is not None and plan["S1"].alternative is not None

    pinned = cand("The pinned launch note", None, kind="idea", idea_id="p", pinned=True)
    plan = rank.assign(slots, [*pool, pinned], matrix=None, recent_topics=[])
    assert plan["S2"].chosen.candidate.idea_id == "p"               # a free slot is better than displacing S1
    assert plan["S1"].chosen.candidate.topic == "Topic for the first slot"


def test_a_fixed_format_slot_takes_only_a_candidate_that_fits_it() -> None:
    slots = [info(1, fmt="video")]
    carousel = cand("Five mistakes in weekly planning", "S1", fmt="carousel", flexible=False, priority="high")
    loose = cand("A short tour of the approval queue", "S1", fmt="image")
    plan = rank.assign(slots, [carousel, loose], matrix=None, recent_topics=[])
    assert plan["S1"].chosen.candidate is loose and plan["S1"].alternative is None
    assert plan["S1"].chosen.view(slots[0]).format == "video"          # the slot's fixed format wins


def test_gaps_raise_and_recent_posts_lower_the_score() -> None:
    matrix = CoverageMatrix(brand_id="br", as_of=TODAY, pillars=["Proof", "People"], cells=[], gaps=[
        CoverageGap(pillar="People", channel="x", format="image", window=30, count=0, target=4.0, missing=4.0),
        CoverageGap(pillar="People", channel="x", format="image", window=90, count=6, target=12.0, missing=6.0)])
    weights = rank.gap_weights(matrix)
    assert weights == {("people", "x", "image"): (1.0 + 0.5) / 2}
    slot = info(1)
    people = cand("Meet the studio team", "S1", pillar="People")
    proof = cand("Meet the studio team", "S1", pillar="Proof")
    assert rank.score(people, slot, gaps=weights, recent=[]) - rank.score(proof, slot, gaps=weights, recent=[]) \
        == rank.GAP_WEIGHT * 0.75
    on_linkedin = info(2, channel="linkedin")
    assert rank.score(people, on_linkedin, gaps=weights, recent=[]) == rank.score(proof, on_linkedin, gaps=weights,
                                                                                  recent=[])
    fresh = rank.score(people, slot, gaps={}, recent=[rank.words("Pricing tiers explained")])
    repeat = rank.score(people, slot, gaps={}, recent=[rank.words("Meet the studio team this spring")])
    assert fresh - repeat > 1.0

    pool = [cand("Meet the studio team", "S1", pillar="Proof", priority="high", kind="idea", idea_id="a"),
            cand("Five designers on how they review", "S1", pillar="People", priority="normal", kind="idea",
                 idea_id="b")]
    plan = rank.assign([slot], pool, matrix=matrix, recent_topics=["Meet the studio team, again"])
    assert plan["S1"].chosen.candidate.idea_id == "b"


def test_two_pinned_ideas_for_one_answered_slot_both_get_in() -> None:
    slots = [info(1), info(2), info(3)]
    pool = [cand("Pinned A: Northwind onboarding", "S1", kind="idea", idea_id="pa", pinned=True),
            cand("Pinned B: the approval queue launch", "S1", kind="idea", idea_id="pb", pinned=True),
            cand("Strategy topic on hiring", "S2"), cand("Strategy topic on pricing", "S2"),
            cand("Strategy topic on security", "S3"), cand("Strategy topic on mobile", "S3")]
    plan = rank.assign(slots, pool, matrix=None, recent_topics=[])
    placed = {found.chosen.candidate.idea_id for found in plan.values() if found.chosen}
    assert {"pa", "pb"} <= placed and all(found.chosen for found in plan.values())


def test_hand_set_topics_and_ideas_count_as_taken() -> None:
    plan = rank.assign([info(1)], [cand("Our team offsite, told by the team", "S1"),
                                   cand("Northwind story", "S1", kind="idea", idea_id="i1"),
                                   cand("A third topic entirely", "S1")],
                       matrix=None, recent_topics=[], taken_topics=["Our team offsite told by the team"],
                       taken_ideas=["i1"])
    assert plan["S1"].chosen.candidate.topic == "A third topic entirely" and plan["S1"].alternative is None
