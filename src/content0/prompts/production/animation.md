<step:animation>
Make a short looping animation for a social post, and write its captions.

THE IDEA (from the person)
{idea}

CREATIVE DIRECTION
{direction}

{remix}THE CANVAS (built by code from the brand's design system)
{canvas}

The same animation is also played at these other sizes, so lay it out relative to the stage (%, vw/vh, flex,
or sizes computed from the stage) rather than in fixed pixels: {other_sizes}

Code has already drawn the frame: the ground colour, the brand's logo (or its name) and the footer, outside a
box called the stage. You write only what happens inside the stage, a <div id="stage"> of stage_px pixels
(width, height). It clips everything outside it.

What you return
- "html": the markup inside the stage. Plain HTML and inline SVG. No <script>, <style>, <img>, <iframe>,
  links, forms, event attributes or outside addresses.
- "css": the styles. Every selector starts with #stage (for example "#stage .title"). @keyframes are allowed.
  Colours only through the variables listed under colours (for example var(--highlight)), or
  color-mix() of two of them. Fonts only through the variables listed under fonts (for example
  font-family: var(--font-headline)). No @import, no url() to outside addresses, no position: fixed.
- "js" (optional, may be ""): a script that defines window.frame = function (t) {{ ... }}. t is the time in
  milliseconds. A player calls frame(t) for every frame, in capture and in the live preview; it also sets every
  CSS animation to time t. Do not start timers, requestAnimationFrame, Date, performance.now, Math.random,
  fetch, storage or eval. frame(t) must draw the whole picture from t alone: the same t always gives the same
  picture. Canvas (<canvas> inside the stage) and SVG are fine.
- "loop_ms": the length of one loop, 2000 to 12000. Everything must be periodic with it: CSS animations use
  animation-iteration-count: infinite and durations that divide loop_ms; frame(t) gives the same picture for t
  and t + loop_ms. The frame at loop_ms must be identical to the frame at 0.
- "title": a short title for the post (at most 80 characters).
- "footer": the source of any number you show, as "Source: ..." when THE IDEA names one, else "".
- "captions": one caption per channel listed under CHANNELS, in the brand's voice, within the character limit.
- "note": one sentence on the idea of the animation.

What good looks like
- One idea, told with motion: numbers that build up, shapes that assemble, a line that draws, a chart that
  grows, a word that lands. Calm, precise, intentional; no bouncing, no flashing, no rainbow.
- Few words on screen (at most max_words_on_screen), large and readable, set in the brand's fonts, with
  generous space. Text stays inside the stage at every moment, also while it moves, and never runs into a
  shape: lay text and graphics out so that each has its own room (text on a shape goes inside its element).
- One clear composition that fills the stage: align the parts on one axis (all centred, or all on one edge)
  and size the main graphic to the stage (it takes at least half of the stage's width or height). Code checks
  that the composition spans at least a third of the stage.
- Use the brand's colours with restraint: the ground, the text colour, and the highlight for the one thing
  that matters. Gradients only between two brand colours.
- Numbers only from THE IDEA; never invent figures or claims.

CHANNELS
{channels}

Return JSON only:
{{"title": "...", "note": "...", "loop_ms": 6000, "html": "...", "css": "...", "js": "...", "footer": "",
  "captions": {{"linkedin": "..."}}}}
