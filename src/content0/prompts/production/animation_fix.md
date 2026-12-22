<step:animation_fix>
Your looping animation was played in a real browser and checked. Correct it so that every issue is gone.

THE IDEA
{idea}

THE CANVAS
{canvas}

CURRENT ANIMATION
loop_ms: {loop_ms}
--- html ---
{html}
--- css ---
{css}
--- js ---
{js}

ISSUES
{issues}

What the issues mean
- not_looping: the frame at loop_ms is not the frame at 0. Make every CSS animation infinite with a duration
  that divides loop_ms, and make frame(t) periodic (use t % loop_ms or sin/cos of 2*PI*t/loop_ms).
- no_motion: nothing visible moves; animate the main elements.
- off_palette: colours that are not the brand's. Use only the colour variables (or color-mix of two of them).
- off_brand_font: use only the font variables.
- outside_safe_area: text leaves the stage at some moment; keep it inside, also while it moves.
- An issue marked "(at W×H)" happens only at that canvas size: the animation is played at several sizes, so
  lay it out relative to the stage (%, flex, vw/vh) instead of in fixed pixels.
- script_error / invalid / blocked_request: the code broke a rule or threw; follow the rules exactly.
- text_overlap: a text runs into a shape (a square, a bar, a circle) at some moment. Give the text its own room
  (shorter text, a smaller size, or more space), or put it inside the shape's element if it belongs on it.
- small_composition: the animation is small on the stage; scale the main graphic and the text up so that the
  composition fills the stage (sizes relative to the stage).
- too_many_words: show fewer words at once.

The same rules as before: selectors start with #stage; no <script>/<style> in the markup; frame(t) draws from
t alone, with no timers, clocks, random numbers or network.

Return the full corrected animation as JSON only:
{{"loop_ms": 6000, "html": "...", "css": "...", "js": "...", "note": "what you changed"}}
