<step:design_fix>
A design you wrote was checked by code and broke the rules listed under VIOLATIONS. Correct it.

{facts}

{visuals}

{rules}

COPY THE DESIGN BELONGS TO
{copy}

CURRENT DESIGN ({kind})
{spec}

VIOLATIONS
{violations}

How to correct
- Return the full corrected design in the same shape as CURRENT DESIGN.
- Change only what is needed to clear every violation; leave everything else exactly as it is.
- Text that does not fit or has too many lines or words: shorten it (fewer words, shorter words); do not
  remove the idea. A number that is not in the copy: replace it with one written the same way in the copy, or
  remove it. A count outside the allowed range: add or remove items, or switch to a visual that fits.
- Do not introduce a new violation: every rule above still applies.
- "note": one short line saying what you changed.

Return JSON:
{{"spec": {shape}, "note": "..."}}
