# Capability: Production (captions, single image, carousel, motion video)

## What It Does
Turns a topic, optional creative direction and references into a post: a caption for each chosen channel and an
on-brand visual (single image, carousel or short motion video) rendered only from the brand's design system.

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| Brand | a brand with a saved version, fonts and logos | person | yes |
| Topic | text, 3-2000 characters; may contain the facts and numbers to use | person | yes |
| Channels | any of LinkedIn company page, X, Instagram | person | at least one |
| Format | auto, single image, carousel, motion video | person | yes (default auto) |
| Creative direction | angle, free notes, visual type, mode, size per channel, slide count, video length, series label, footer source and data basis | content head or editor | no |
| References | pasted text, links, PDF, TXT, MD (read by the agent); images (shown to reviewers only) | person | no |
| Brand knowledge | passages found in the brand's sources | system | automatic |
| Approved posts | recent approved posts of the brand, as examples and as "already used" openings | system | automatic |

## Outputs
| Output | Type | Destination |
|---|---|---|
| Plan | key message, angle, why this format, facts used, assumptions, gaps, warnings, conflicts between direction and brand rules | post page |
| Caption per channel | text within the channel's limit, editor score and notes, flags | post page, library |
| Single image | up to two design options; one PNG per size needed by the chosen channels | post page, download |
| Carousel | 3-10 slides as PNG per size; a PDF of the slides | post page, download |
| Motion video | MP4 and GIF per size, a poster frame, the composed frame of every scene | post page (player), download |
| Design note | two lines: the layout choice and why; anything changed | post page |
| Check results per image, slide and scene | pass, fail, warning or skipped per rule | post page (`preflight.md`) |
| Live progress | steps with status, detail and duration | post page while it runs |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| LLM | plan; write captions; review them as an editor; write the on-image content; write the motion | per step in `agent.md`: split and retry; captions are never lost because a later step failed; a caption whose review cannot complete is kept and flagged; a visual that cannot be designed is shown as failed with the reason and a retry |
| Web pages | read reference links | a warning on the plan; production continues |
| Headless browser | render images, slides and video frames; measure the page | the visual is marked failed with the reason; captions are kept |
| ffmpeg | encode MP4 and GIF | video marked failed with what to install; if ffmpeg is absent the video format is offered as unavailable up front |

## Business Rules
- The agent proposes; creative direction leads. Explicit overrides (format, visual, mode, size, slide count,
  length, series label, source) are applied exactly. The angle and notes are followed before learned preferences
  and brand defaults.
- Direction never overrides a brand rule. A conflict is reported on the plan and the brand rule is followed.
- Facts come only from the topic, the references and the brand's sources. No invented numbers, customers,
  quotes, dates or features. Numbers on a visual must occur in the copy.
- The visual is built from the design system's data alone: sizes, margins, anatomy, fonts, colours, allowed
  visual types. Nothing about any tenant is in code.
- The visual type is chosen from the content among the brand's allowed types (a number, comparable shares, a
  before and after, a ranking, steps, a statement), unless the direction fixes it.
- Each chosen channel gets the size the direction names, else the brand's default size for that channel.
  Channels whose sizes have the same dimensions share one render.
- The mode is the one in the direction, else the brand's default; where the brand says to ask, the form asks.
- The footer states the source and data basis when given; when not, it says so with the brand's wording. It is
  never invented.
- A carousel slide and a video scene each follow the brand's anatomy and copy rules on their own.
- Motion only moves what is already on the scene. Every scene comes to rest on exactly the picture a still
  would show, and that picture is checked like a still.
- Failed checks are shown, never hidden, and never block saving a draft.
- Every production, edit and refine creates a revision.
- Platform limits: LinkedIn 3,000 characters; X 280 characters; Instagram 2,200 characters and at most 30
  hashtags. A caption over the limit is flagged.

> **Assumed (A03):** one post per create run in Phase 1. The weekly batch (Phase 2) produces several at once
> with the same pipeline.

> **Assumed (A04):** format "auto" chooses between single image and carousel. Video is made only on request.

> **Assumed (A05):** a single image gets up to two design options when the brand asks for options; the first is
> selected until the person picks. Carousels and videos get one.

> **Assumed (A07):** a carousel has 3 to 10 slides. For LinkedIn the slides are also exported as one PDF, which
> the ready-to-post pack offers for posting as a document.

> **Assumed (A08):** a motion video has 1 to 5 scenes, lasts 6 to 20 seconds, has no audio, and is exported as
> MP4 (30 frames a second) and GIF (540 px wide, 15 frames a second).

> **Assumed (A09):** a video size with an odd width or height is exported with one pixel of padding in the
> ground colour, and says so.

> **Assumed (A15):** X captions are single posts of at most 280 characters. Threads are not part of the MVP.

> **Assumed (A23):** no generated or stock imagery. Visuals are typography, data marks and the brand's logo.

> **Assumed (A24):** captions and on-image text are written in the brand profile's language (English by
> default); one language per post.

## Success Criteria
- [ ] Creating a post for LinkedIn and X returns two captions, each within its channel's limit or flagged.
- [ ] With the smallTech fixture brand, a topic containing one percentage produces an image that passes every
      check and whose numbers all occur in the topic or captions.
- [ ] LinkedIn and X chosen together yield two renders at the brand's default sizes for those channels
      (1080×1350 and 1600×900 for the fixture); LinkedIn and Instagram with equal sizes yield one shared render.
- [ ] A direction fixing visual type, mode and size is reflected exactly in the asset's spec and render.
- [ ] A direction that asks for a question as headline, for a brand that forbids question marks, yields a
      statement headline and a conflict note on the plan.
- [ ] Format carousel yields 3-10 slides, each with its own check results, and a PDF with the same page count.
- [ ] Format video yields an MP4 whose duration is within 6-20 s and whose size is the requested size (plus the
      disclosed one-pixel padding where needed), a GIF with at least 10 frames, and a composed frame per scene
      that passes the checks.
- [ ] A video whose model-written motion never validates still completes with the default motion and says so.
- [ ] With the model returning invalid output for the review step, the post is saved with its captions flagged
      as unreviewed and the run does not fail.
- [ ] With the model's reply for a multi-caption batch cut off, the batch is split and all captions are written.
- [ ] A topic containing `<script>` or an `onerror` attribute appears as literal text in captions, on the image
      and in the web app.
- [ ] Production for a brand of tenant `alpha` uses no source text, example or file of tenant `beta`.
