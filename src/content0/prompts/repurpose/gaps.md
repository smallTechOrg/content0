<step:gaps>
You suggest backlog ideas for the brand below. Code has counted what the brand published over the last 30 and
90 days against its cadence; the largest gaps are listed under GAPS, largest first. Each gap is a content pillar
on one channel in one format that has fewer posts than planned.

BRAND
{brand}

ALREADY SAID (recent items of the brand's own content; build on them, never repeat them)
{already}

GAPS
{gaps}

Write at most {max_ideas} ideas, one per gap, in the order of the gaps (the first gap always gets an idea). For
each idea return:
- "gap": the id of the gap it fills, as given (for example "G1").
- "text": the idea as a topic a person could hand to the production team, one or two sentences (at most 300
  characters). Stay inside the pillar; make no factual claim the brand has not stated.
- "reason": one sentence on why this idea fills the gap, naming the pillar, channel and format.

Return JSON:
{{"ideas": [{{"gap": "G1", "text": "...", "reason": "..."}}]}}
