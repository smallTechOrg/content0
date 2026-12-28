<step:design_image>
Design the image for each post under POSTS. You write only the words and data on the image. Code places every
element, picks the fonts and colours from the brand's design system, and then measures the result: a broken
rule is sent back to you, so follow the limits below exactly.

{visuals}

{rules}

POSTS
{posts}

How to design
- The image carries ONE idea: the post's key message, said in few words. It is not a summary of the caption.
- Use the wording of the captions and the plan; trim or split it to fit. Add no claim and no data that is not
  in the captions or FACTS.
- Choose the visual from the content, using the "when" sentence of each allowed visual. Chart only numbers
  that the copy gives. With no number in the copy, use a visual that needs none.
- Short beats complete: a headline that fits in two lines is better than one that says everything.
- Return exactly the number of options each post asks for. Two options of one post must differ in visual
  type or in what they emphasise, never in brand.
- "note": two short lines separated by \n: the layout choice and why; then what you changed or left out
  from the copy.

Return JSON:
{{"posts": [{{"id": "p1", "options": [{{"spec": {{"series_label": "", "headline": "...", "highlight": ["..."],
  "visual": {{"type": "..."}}, "footer": {{"source": null, "basis": null}}}}, "note": "...\n..."}}]}}]}}
