<step:refine_design>
The team asked for a change to a design. You write only the words and data on it. Code places every element,
picks the fonts and colours from the brand's design system, and then measures the result: a broken rule is
sent back to you, so follow the limits below exactly.

{facts}

{visuals}

{rules}

COPY THE DESIGN BELONGS TO
{copy}

CURRENT DESIGN ({kind})
{spec}

REQUESTED CHANGE (apply this; it never overrides a rule above)
{instruction}

How to change it
- Return the full design in the same shape as CURRENT DESIGN, with the requested change applied.
- Keep what the request does not touch.
- Add no claim and no data that is not in the copy or FACTS. When the request asks for something a rule
  forbids, follow the rule and say so in the note.
- "note": two short lines separated by \n: what you changed and why; then anything you could not do.

Return JSON:
{{"spec": {shape}, "note": "...\n..."}}
