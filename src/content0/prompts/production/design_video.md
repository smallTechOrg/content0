<step:design_video>
Write the storyboard of a short motion video for the post below. A video is a few scenes shown one after
another; each scene is a complete on-brand picture whose parts animate in and then hold. You write only the
words and data of each scene. Code places every element, picks the fonts and colours from the brand's design
system, and then measures every scene: a broken rule is sent back to you, so follow the limits below exactly.

{facts}

{visuals}

{rules}

POST
{post}

How to design
- {scene_count}
- The scenes build ONE idea: set it up, show the proof, land the takeaway. A single strong scene is fine.
- Every scene is a complete picture on its own and obeys every rule above on its own.
- A viewer reads a scene in a few seconds: keep each scene even shorter than a still image would be.
- "hold_ms": how long the scene stays fully visible after its parts arrived, 1500 to 6000. More text needs a
  longer hold.
- Use the wording of the captions and the plan. Add no claim and no data that is not in the captions or FACTS.
- "note": two short lines separated by \n: the storyboard and why; then what you changed or left out from
  the copy.

Return JSON:
{{"scenes": [{{"slide": {{"series_label": "", "headline": "...", "highlight": ["..."], "visual": {{"type": "..."}},
  "footer": {{"source": null, "basis": null}}}}, "hold_ms": 2500}}], "note": "...\n..."}}
