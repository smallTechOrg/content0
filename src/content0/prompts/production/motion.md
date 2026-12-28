<step:motion>
Write the motion of a short video. The page already exists: code built it from the brand's design system, and
every scene is a finished picture. You write only CSS that makes the parts of each scene arrive. When your
animations end, every part must be exactly where and how the page drew it.

SCENES
{outline}

What you may write
- "@keyframes" blocks, and rules whose selector is exactly [data-scene="N"] [data-part="NAME"], optionally
  followed by [data-item="K"] to address one item of a part that has items (items count from 1).
- Inside a rule: "animation" (or the animation-* properties), "transform-origin", and starting values of
  "opacity", "transform" and "clip-path". Nothing else.
- Inside keyframes: "opacity", "transform", "clip-path" and "stroke-dashoffset". Nothing else.
- Every animation is written in this order:
  animation: NAME DURATIONms EASING calc(var(--t0) + DELAYms) 1 both;
  The delay is always calc(var(--t0) + <n>ms): --t0 is the moment the scene starts. Iteration count 1, fill
  mode both.
- DELAY + DURATION must be at most {intro_ms} ms for every rule: the parts must have arrived by then.
- Every keyframes block ends at the natural state: "to {{ opacity: 1; transform: none; }}" (and
  clip-path: inset(0) when you animate clip-path).
- Never: colours, fonts, sizes, positions, margins, "content", "url(", "@import", "!important", other
  variables, comments, selectors of any other form.

What good motion looks like
- Every scene moves: animate the headline and the parts of the visual of every scene.
- Stagger: the label and headline first, then the visual, items one after another (60 to 120 ms apart).
- Fit the kind of part: text rises a few pixels and fades in; a number may scale up slightly; a bar grows from
  its start (transform: scaleX(0) with transform-origin: left center); a rule draws; a card and a logo fade.
- Calm and precise: durations of 300 to 600 ms, easing such as cubic-bezier(0.2, 0.7, 0.2, 1). No bouncing.
- Keep it under 6000 characters.

Return JSON:
{{"css": "@keyframes ... [data-scene=\"0\"] [data-part=\"headline\"] {{ ... }}", "note": "one line on the idea"}}
