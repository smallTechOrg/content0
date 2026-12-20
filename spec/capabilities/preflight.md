# Capability: Preflight

## What It Does
Checks every rendered image, carousel slide and video scene against the rules of the brand's own design system
and reports pass or fail per rule, so a failure is fixed or disclosed and never hidden.

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| The brand's design system, fonts and logos | data | the brand version used for the render | yes |
| The on-image content | series label, headline, visual data, footer | the asset | yes |
| The measured page | every text layer (text, font family, whether that font loaded, weight, size, tracking, colour, box, line count, overflow), every shape (role, fill, box), every image (which file, box, proportions), canvas size and ground, effects found | renderer | yes |
| The PNG | pixels | renderer | yes |
| The copy the numbers may come from | captions, topic, direction notes, cited facts | post | yes |

## Outputs
| Output | Type | Destination |
|---|---|---|
| Report per image, slide and scene | one result per enabled rule: pass, fail, warning or skipped, with a plain message and measurements | post page, library summary, approval rule |
| Fixable failures | the failures a change of on-image text can fix | the agent's one design-fix round |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| none | preflight is deterministic: no model, no network, no browser | a rule that cannot be evaluated is reported as skipped with the reason |

## Business Rules
The rules a brand has switched on, with the severity it chose (fail or warning). Each takes its numbers from
the design system; none has a brand value of its own.

| Rule | Passes when |
|---|---|
| `canvas_size` | the PNG is exactly the width and height of its size. For video, one pixel of padding on an odd dimension is accepted and noted. |
| `safe_margin` | every text, shape and logo box lies at least the safe margin inside the canvas. |
| `fonts` | every text layer's family is one of the allowed families, is the family its text role names, has that role's weight, and the font file actually loaded (no fallback). |
| `logo` | the logo is the brand's uploaded file for the mode's ground, in its own proportions (within 1%), not recoloured or cropped (it is drawn from the file), and present where the anatomy requires it. |
| `color_mode` | the canvas ground is the mode's ground colour and body text is the mode's text colour. |
| `approved_colors` | every colour used by a text or shape layer is in the palette, and every dominant colour of the PNG outside the logo box (each covering at least 0.5% of the canvas) is within a small distance of a palette colour. |
| `contrast` | every text layer has a contrast ratio of at least 4.5 against what is behind it, or 3.0 for text of display size. |
| `numbers_match` | every number on the image (digits with their unit or percent sign) occurs in the copy it came from; a stat row's filled share equals its number. |
| `source_footer` | the footer is present and follows the template, or is exactly the brand's "missing source" wording. The latter passes with a note that no source was given. |
| `question_marks` | no question mark appears in any on-image text. |
| `max_words` | the words in the counted parts are at most the limit. |
| `anatomy` | every required region is present once, regions appear in the anatomy's order from top to bottom, each is aligned as declared, and there is exactly the allowed number of hero visuals. |
| `headline` | the headline has at most its line limit, and the number of highlighted phrases is within the declared bounds, in the highlight colour. |
| `text_fits` | no text layer overflows its box or was cut. |
| `mark_share` | colours reserved for data marks appear only on data marks and cover at most their allowed share of the canvas. |
| `effects` | no gradient, shadow, outline or photo appears where the brand forbids it. |
| `text_case` | each text layer follows its role's case (for example uppercase labels, sentence-case headlines). |
| `label_not_tagline` | the series label is not the brand's tagline, where the brand forbids that. |
| `visual_allowed` | the visual type is one the brand allows, within its option bounds (rows, bars, steps). |
| `render_clean` | the page loaded with no script error and no blocked request. |
| `motion` (video) | the motion passed its check: something moves in every scene, and every scene comes to rest on the still composition. Default motion passes with a note. |

- A report passes when no result is a fail. Warnings and skipped rules do not fail it.
- Every enabled rule yields exactly one result. Failures are listed first and shown in red.
- Preflight runs after every render: first production, manual edit, refine, restore.
- The agent gets one round to fix failures that on-image text can fix. What still fails stays visible.
- An asset with any failed slide is marked "flagged". A flagged asset can be saved, reviewed and, with a stated
  reason from an admin, approved; the reason is shown on the post.
- Checks are independent of the renderer's intent: they read the measured page and the pixels.

> **Assumed (A11):** the word limit counts the headline and the hero visual's text; the series label and the
> source footer are not counted.

> **Assumed (A14):** approving a post with a failed check needs an admin and a written reason of at least 10
> characters, which is stored and displayed ("fix it or disclose it").

## Success Criteria
- [ ] For a render of the smallTech fixture brand, every rule in its preflight list yields a result and all pass.
- [ ] Each rule has a failing case in the tests that it catches and names: a wrong canvas size; a box 40 px from
      the edge with a 48 px margin; a text layer in a family outside the allowed list; an allowed family that
      did not load; a colour outside the palette; text with contrast 2.1; a number absent from the copy; a
      missing footer; a "?" in the headline; 36 words with a limit of 35; the footer above the headline; a
      four-line headline with a limit of three; an overflowing caption; data-mark colour on 8% of the canvas
      with a 5% limit; a shadow; a lowercase label; the tagline as series label; a seventh ranked bar with a
      limit of six.
- [ ] The same input always gives the same report.
- [ ] A design system with a rule switched off yields no result for that rule; with severity "warning" a
      violation yields a warning and the report still passes.
- [ ] The web app shows one row per rule for the selected slide, failures first, and the summary count matches.
- [ ] Approving a post with a failed check as admin without a reason is refused; with a reason it succeeds and
      the reason is shown.
