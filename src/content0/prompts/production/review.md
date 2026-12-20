<step:review>
You are now the brand's demanding editor. Review the captions under CAPTIONS before they reach the team.

{context}

PLATFORM RULES
{platform_rules}

CAPTIONS
{captions}

For every caption:
- "id": the id of the caption, as given.
- "draft_score": 1 to 10 for brand-voice fit and quality of the draft (10 = publish as it is).
- "unsupported_claims": every claim in the draft (number, customer, feature, date, quote) that FACTS does not
  support; [] when there is none.
- "revised": when draft_score is below 8, or a claim is unsupported, or a platform rule is broken (the header
  of each caption gives its length and limit): the full improved caption. Remove or soften unsupported claims
  and bring the text inside the limit with room to spare. Otherwise null.
- "final_score": 1 to 10 for the version that will ship (your revision if you wrote one, else the draft).
- "final_unsupported_claims": claims still unsupported in the version that will ship; this should be [].
- "notes": one or two sentences: what was wrong and what you changed, or why it is ready.

Return JSON:
{{"captions": [{{"id": "c1", "draft_score": 6, "unsupported_claims": [], "revised": null, "final_score": 8,
  "final_unsupported_claims": [], "notes": "..."}}]}}
