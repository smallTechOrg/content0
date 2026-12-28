<step:design_carousel>
Design a carousel for the post below: a sequence of slides a reader swipes through. You write only the words
and data on each slide. Code places every element, picks the fonts and colours from the brand's design system,
and then measures every slide: a broken rule is sent back to you, so follow the limits below exactly.

{facts}

{visuals}

{rules}

POST
{post}

How to design
- {slide_count}
- Slide one is the cover: it states the promise of the carousel. The last slide closes: the takeaway or the
  next step. Every slide in between carries exactly one point.
- Every slide is a complete picture on its own: its own headline, its own visual, and it obeys every rule
  above on its own (word limit, numbers, highlight).
- Use the wording of the captions and the plan; trim or split it to fit. Add no claim and no data that is not
  in the captions or FACTS. Chart only numbers that the copy gives; slides without a number use a visual that
  needs none.
- Vary the visual across slides only when the content calls for it.
- "note": two short lines separated by \n: the structure you chose and why; then what you changed or left out
  from the copy.

Return JSON:
{{"slides": [{{"series_label": "", "headline": "...", "highlight": ["..."], "visual": {{"type": "..."}},
  "footer": {{"source": null, "basis": null}}}}], "note": "...\n..."}}
