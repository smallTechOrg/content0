<step:plan>
Plan the social posts listed under POSTS. A plan fixes the angle, the facts and the attribution once, so that
the captions and the image agree.

{direction_rules}

POSTS
{posts}

For every post return:
- "id": the id of the post, as given.
- "title": a working title of at most 8 words (a label for the team, not a headline).
- "key_message": the single idea the post leaves behind, one sentence.
- "angle": how the post approaches it, one sentence. When the creative direction gives an angle, use it.
- "audience_insight": what this audience cares about here, one sentence.
- "format": "image" or "carousel". Choose "carousel" only for a sequence of three or more distinct points or
  for long source material; otherwise "image". When the post says its format is fixed, repeat that format.
- "format_reason": one short sentence.
- "facts_to_use": the ids of the facts the post should rest on (for example ["K1", "R1"]); [] when there are
  none.
- "attribution": {{"source": ..., "basis": ...}}. "source" is who the main number or claim comes from, and
  "basis" is what it was measured on (sample, period, method). Copy both word for word from GIVEN FACTS or from
  FACTS. Use null for each one that is not stated there. Never invent an attribution.
- "series_label": a short label (at most 4 words) naming the series or theme this post belongs to: from the
  creative direction if it gives one, else one of the brand's series or content pillars. Never the tagline.
- "assumptions": things you had to assume because the topic did not say.
- "gaps": facts that would make the post stronger but are missing from both GIVEN FACTS and FACTS.
  A figure or claim the team gave is not missing; only its source or basis can be, when neither is stated.
- "direction_conflicts": every place where the creative direction asks for something a brand rule forbids
  (you follow the rule); [] when there is none.

Return JSON:
{{"posts": [{{"id": "p1", "title": "...", "key_message": "...", "angle": "...", "audience_insight": "...",
  "format": "image", "format_reason": "...", "facts_to_use": [], "attribution": {{"source": null, "basis": null}},
  "series_label": "...", "assumptions": [], "gaps": [], "direction_conflicts": []}}]}}
