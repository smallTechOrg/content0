<step:motion_fix>
The motion CSS you wrote for a video was checked in a real browser and has the problems listed under ISSUES.
Correct it.

SCENES
{outline}

CURRENT CSS
{css}

ISSUES
{issues}

The rules, again
- Only "@keyframes" blocks and rules whose selector is exactly [data-scene="N"] [data-part="NAME"], optionally
  followed by [data-item="K"]. Use only the parts listed under SCENES.
- Inside a rule: "animation" (or animation-*), "transform-origin", starting values of "opacity", "transform",
  "clip-path". Inside keyframes: "opacity", "transform", "clip-path", "stroke-dashoffset".
- animation: NAME DURATIONms EASING calc(var(--t0) + DELAYms) 1 both; and DELAY + DURATION at most
  {intro_ms} ms.
- "shows no motion": that scene needs visible animation on its headline and visual parts.
- "does not come to rest on the still composition": some keyframes do not end at the natural state. End every
  keyframes block with "to {{ opacity: 1; transform: none; }}" and do not leave a starting value that the
  animation does not bring back.
- Never colours, fonts, sizes, positions, "content", "url(", "@import", "!important", other variables, comments.

Return the full corrected CSS as JSON:
{{"css": "...", "note": "one line on what you changed"}}
