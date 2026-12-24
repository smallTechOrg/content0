<step:candidates>
Propose topics for the brand's open posting slots of the week {week}. Code ranks your candidates and picks one
per slot afterwards, so give two distinct, good candidates for EVERY slot listed under SLOTS.

STRATEGY (the brand's content pillars with their target share, offerings, goals)
{strategy}

COVERAGE GAPS (counted by code: pillar, channel and format below their planned share, largest first)
{gaps}

IDEAS (the team's backlog; [pinned] ideas must be proposed this week)
{ideas}

PROPERTY ITEMS (the brand's own articles not yet turned into posts; a post may retell one)
{items}

COMPANY ACTIVITY (recent news from the company's other agents)
{activity}

ALREADY SAID (passages of the brand's own published content; build on them, never repeat them)
{already}

POSTED IN THE LAST 90 DAYS (topics and openings; do not repeat them)
{posts}

WHAT THIS TEAM PREFERS
{notes}

SLOTS
{slots}

Rules:
- Every topic comes from exactly one source, named in "source": an idea ("kind": "idea", "ref": its id such as
  "I3"), a property item ("kind": "property_item", "ref": e.g. "P1"), company activity ("kind": "activity",
  "ref": its id), or the strategy ("kind": "strategy", "ref": null, "title": the pillar, offering or goal it
  serves). Never invent an id.
- A topic is what a person would hand to the production team: one or two sentences (at most 300 characters)
  saying what the post is about and the point it makes. Stay inside the facts given above; invent no numbers,
  customers or features.
- No two candidates in your whole reply share a topic, and none repeats a topic already posted.
- Prefer candidates that close a coverage gap for the slot's channel, that serve the slot's pillar or theme
  when it has one, and that the backlog ranks high. Propose every [pinned] idea at least once.
- "pillar": one of the brand's content pillars, exactly as written under STRATEGY (null when the brand has none).
- "why_now": one sentence on why this topic fits this week and this slot.
- "format": "image", "carousel" or "video". When the slot's format is fixed, repeat it; otherwise choose
  "carousel" only for a sequence of three or more points and "image" otherwise.

Return JSON:
{{"slots": [{{"slot": "S1", "candidates": [{{"topic": "...", "pillar": "...", "why_now": "...",
  "source": {{"kind": "idea", "ref": "I1", "title": "..."}}, "format": "image"}}, {{"topic": "...", "pillar": "...",
  "why_now": "...", "source": {{"kind": "strategy", "ref": null, "title": "..."}}, "format": "carousel"}}]}}]}}
