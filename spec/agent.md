# Agent design (AI-native lens): content0

**Conclusion: AI capabilities are core.** content0 exists to turn a brand's own material into a usable brand
profile and design system, and to turn a topic plus creative direction into on-brand captions, images,
carousels and motion videos. Language models do the reading, planning and writing. Everything that must be
exact is deterministic code: layout, rendering, fonts, colours, preflight, status rules, tenancy.

The dividing line, used throughout:

| The model decides | Code decides |
|---|---|
| What a guideline document means; a proposed profile and design system | Whether that proposal is valid; whether a quoted source really says it |
| Angle, caption text, which visual fits the content, the words on the image | Where every element sits, which font and colour it gets, whether it fits |
| How parts of a video scene move | Whether the motion is allowed, whether the final frame equals the still |
| Which topics to propose for a week, and why | Slot assignment, coverage counts, what is published where |
| Nothing about approval | Pass or fail of every preflight rule; a person approves |

## Patterns chosen (citing `support/patterns/agentic-ai.md`)

| # | Pattern | Where | Why |
|---|---|---|---|
| 1 | Prompt chaining | brand import: gather → profile → tokens → rules → validate; production: plan → draft → review → design → (motion) | Ordered steps, each consuming the previous output. |
| 6 | Planning | `plan` step before any writing; storyboard before any video; weekly plan before production | Fixes angle, facts, attribution and format once, so captions and image agree and the plan can be shown to the content head. |
| 3 | Parallelisation (sectioning) | batches of 3-4 artifacts per call, bounded concurrency `CONTENT0_LLM_PARALLEL` | Keeps every reply far below the output limit and cuts latency. |
| 4 | Reflection with a separate editor | `review` step: a second prompt scores, fact-checks against the allowed facts and rewrites weak drafts | Measurably better captions than a single pass (kept from the current app). One pass, never a loop. |
| 5 + 4 | Tool use as evaluator-optimiser | renderer + preflight after every design; render check after every motion attempt; concrete failures fed back, bounded | The model cannot see its output. A real browser and deterministic rules give objective signals. |
| 14 | Knowledge retrieval | BM25 search over the brand's sources for every plan, draft and refine | Facts come from the tenant's own material; corpora exceed what fits in a prompt. |
| 13 | Human in the loop | proposal review before a brand version exists; creative direction before production; edit, refine, pick an option; review and final approval; curation of the weekly batch | The agent proposes, the content head's judgement leads. Nothing is published or becomes brand truth without a person. |
| 18 | Guardrails | schema validation of every model output; copy rules checked before rendering; allow-list for motion CSS; offline render pages; escaping everywhere; number matching | Model output is untrusted. |
| 12 | Exception handling and recovery | provider-boundary retries; split-and-retry of failed batches; review never fails the run; design failure never loses captions; preset motion fallback; flagged, never hidden | Stated per step below. |
| 8 + 9 | Memory, learning and adaptation (Phase 2 on) | approved posts as examples; used hooks to avoid repeats; edit and refine history distilled into visible brand notes; performance summaries (Phase 4) | Behaviour should improve with use, and the content head can read and switch off every learned note. |
| 20 | Prioritisation (Phase 2) | weekly batch: candidates ranked against coverage gaps, backlog priority and recency | More ideas than slots. |
| 10 | MCP (Phase 3) | content0 exposes its tools at `POST /mcp` for Slack and Claude through Zer0; it calls other agents' MCP tools for company activity | The Zer0 agent standard. |
| 16 | Resource-aware optimisation | fast model for plan and review; one LLM pass per step; rendering and preflight cost no tokens; usage ledger per tenant | High volume at enterprise scale. |
| 19 | Evaluation and monitoring | `llm_call`, `job_step`, `render`, `motion_check`, `preflight` logs; live gate tests; the contact sheet | Every step is observable; visuals are looked at, not only asserted. |

### Why not a free-form ReAct loop (the default floor)

The tools here (search, render, preflight, export) must run at fixed points, every time: preflight after every
render, the render check after every motion attempt. Letting the model choose when to call them adds tokens and
the risk of a skipped check, with no upside. The orchestrator always runs the tool and feeds the observation
back in a bounded loop. That keeps the intent of the floor (act, observe, revise) with predictable cost and
duration. The one place a tool-calling loop is planned is the Phase 3 MCP surface, where the caller's model (in
Slack or Claude) drives content0's tools.

### Considered and rejected

- **Routing (#2):** one pipeline serves every request. Choosing format and visual type is a field of the plan and
  the design, validated against the brand's allowed list, not a separate classifier.
- **Multi-agent collaboration (#7), A2A (#15):** writer, editor and designer are steps with different prompts
  sharing one state. Separate agents would add coordination cost and nothing else. Calls to other Zer0 agents
  (Phase 3) are plain MCP tool calls.
- **Image-generation models:** the gateway serves none, brand guidelines commonly forbid stock imagery, and a
  generated picture cannot be held to a design system. Visuals are rendered from data (A23).
- **Model-written full HTML for images or video** (how the animation lab worked): rejected for brand safety. The
  model would choose colours, fonts and positions. Here the document is built by code from the design system and
  the model writes only motion (see "Motion video").
- **Vision-model judging of renders:** the checks that matter (font, colour, margin, size, words, numbers) are
  exact in the DOM. A judge would be slower, costlier and less reliable. Taste is the reviewer's.
- **LLM-generated code execution (#22):** no open-ended questions over data in the MVP. Performance views
  (Phase 4) are fixed aggregates.
- **Exploration (#21), goal setting (#11):** bounded loops with explicit stop conditions cover it.
- **Embeddings for retrieval:** BM25 over brand-sized corpora is enough, has no extra provider and behaves the
  same on both database engines (A29).
- **An agent framework:** fixed pipelines with batch fan-out are clearer as plain `asyncio` (A36).

## The design system (data, not code)

The renderer and preflight read only this document. No tenant, brand, hex value or font name exists in code.
The model is `contracts/design_system.py :: DesignSystem`; it is stored in `brand_version.design_system`.

### Fixed vocabularies (what code understands)

| Vocabulary | Values |
|---|---|
| Colour roles | required `ground`, `text`, `highlight`; optional `muted_text`, `line`, `on_highlight`, `card_ground`, `card_border`, `neutral_mark`, `empty_mark`, `positive_mark`, `negative_mark`, `pending_mark` |
| Text roles | required `headline`, `label`, `body`, `footer`; optional `caption`, `hero_number`, `stat_number`, `step_number`, `axis`, `quote` |
| Anatomy parts | `logo`, `series_label`, `headline`, `subhead`, `hero_visual`, `cta`, `footer`, `page_indicator` |
| Slots | `top`, `upper`, `middle`, `lower`, `bottom` (stacked in this order) |
| Flows | `stack` (one column), `split` (headline group left, hero visual right; top and bottom slots span the width) |
| Visual types | `hero_number`, `stat_rows`, `compare_bars`, `ranked_bars`, `steps`, `quote` |
| Preflight rules | `canvas_size`, `safe_margin`, `fonts`, `logo`, `color_mode`, `approved_colors`, `contrast`, `numbers_match`, `source_footer`, `question_marks`, `max_words`, `anatomy`, `headline`, `text_fits`, `mark_share`, `effects`, `text_case`, `label_not_tagline`, `visual_allowed`, `render_clean`, `motion` |

Fallbacks for optional roles (generic, in `design/defaults.py`): `muted_text`→`text`; `line`→`muted_text`;
`card_ground`→`ground`; `card_border`→`line`; `neutral_mark`→`line`; `empty_mark`→`line`;
`positive_mark`→`highlight`; `negative_mark`→`text`; `pending_mark`→`muted_text`; `on_highlight`→ whichever of
`ground` and `text` contrasts more with `highlight`. Text roles: `caption`→`body`; `hero_number`, `stat_number`,
`quote`→`headline`; `step_number`→`label`; `axis`→`caption`.

> **Assumed (A10):** the renderer ships a library of six visual types. A design system chooses which are allowed
> and sets their options. Guidance that describes a visual outside the library is mapped to the nearest type and
> listed for the reviewer under "could not be expressed"; the library grows by adding a type to code, never by
> brand-specific code.

### Schema

```jsonc
{
  "schema_version": 1,

  // Every colour that may appear. "Only approved colours" means: only these (the logo file is exempt).
  "palette": [                                   // 2-24 entries, tokens unique, kebab-case
    {"token": "string", "name": "string", "hex": "#RRGGBB", "usage": "string"}
  ],

  // 1-4 modes. Each maps colour roles to palette tokens.
  "modes": {
    "<mode key>": {
      "label": "string",
      "logo_ground": "light | dark",             // which uploaded logo variant this mode uses
      "roles": {"ground": "<token>", "text": "<token>", "highlight": "<token>", "...": "<token>"}
    }
  },
  "default_mode": "<mode key> | null",           // null = the person is asked

  "color_rules": [                               // each is one of these kinds
    {"kind": "roles_only_on", "roles": ["positive_mark", "negative_mark", "pending_mark"], "parts": ["data_mark"]},
    {"kind": "max_area_share", "roles": ["positive_mark", "negative_mark", "pending_mark"], "max_share": 0.05},
    {"kind": "text_color_min_role", "role": "highlight", "modes": ["<mode key>"], "text_roles": ["headline", "hero_number"]},
    {"kind": "text_on_role", "on": "highlight", "use": "on_highlight"}
  ],
  "effects": {"gradients": false, "shadows": false, "outlines": false, "photos": false},
  "shapes": {
    "card": {"border_width_px": 1.5, "radius_px": 16},
    "rule_width_px": 1, "bar_radius_px": 0, "dot": {"shape": "circle", "size_ratio": 0.022}
  },

  "fonts": {
    "families": ["string"],                      // the only families allowed on any text layer
    "on_missing": "fail | fallback",             // fail = stop and flag, never substitute
    "fallback_family": "string | null"
  },
  "text_roles": {
    "<text role>": {
      "family": "string", "weight": 100-900, "style": "normal | italic",
      "tracking_em": -0.2..0.5, "case": "sentence | upper | title | as_given",
      "size": {"start": 0.01..0.6, "min": 0.01..0.6},   // fraction of the canvas short side; fitted between them
      "line_height": 0.9..2.0, "max_lines": 1..12
    }
  },

  "sizes": [                                     // 1-12; keys unique
    {"key": "string", "label": "string", "channel": "linkedin | x | instagram",
     "width": 320..4096, "height": 320..4096, "flow": "stack | split", "default_for_channel": true}
  ],
  "default_size": "<size key>",
  "margins": {"safe_px": 0..400, "gutter_px": 0..200},

  "anatomy": {
    "regions": [                                 // order within a slot is list order
      {"part": "logo", "slot": "top", "align": "left | center | right", "required": true,
       "height_ratio": 0.02..0.2,                // logo height as a fraction of the canvas short side
       "min_height_px": 0..400, "clear_space_ratio": 0..2},   // minimum size; clear space as a multiple of logo height
      {"part": "series_label", "slot": "top", "align": "center", "text_role": "label", "required": true,
       "forbid_tagline": true},
      {"part": "headline", "slot": "upper", "align": "left", "text_role": "headline", "required": true,
       "max_lines": 3, "highlight": {"min": 1, "max": 1, "role": "highlight"}},
      {"part": "hero_visual", "slot": "middle", "required": true},
      {"part": "footer", "slot": "bottom", "align": "center", "text_role": "footer", "required": true,
       "template": "Source: {source} · Data: {basis}", "missing_text": "Source: [source not provided]"}
    ],
    "carousel": {"page_indicator": false}
  },

  "visuals": {
    "allowed": [
      {"type": "<visual type>", "when": "plain sentence shown to the designer step", "options": {}}
    ],
    "rules": {"chart_when_numbers": true, "only_numbers_from_copy": true, "max_hero_visuals": 1}
  },
  // options per type:
  //   hero_number   {"caption_lines": 1}
  //   stat_rows     {"min_rows": 2, "max_rows": 3, "dots": 5}            // filled = round(percent / 100 * dots)
  //   compare_bars  {"card": true, "labels": "above", "axis": "below", "changed_roles": ["positive_mark", "highlight"],
  //                  "unchanged_role": "neutral_mark", "dashed_arrow_if_moved": true}   // no change is drawn in unchanged_role
  //   ranked_bars   {"min_bars": 3, "max_bars": 6, "sort": "desc", "highlight_key": true}
  //   steps         {"min_steps": 2, "max_steps": 5, "numbered": true, "rule_between": true}
  //   quote         {"attribution": true}

  "copy_rules": {
    "max_words": 35, "max_words_parts": ["headline", "hero_visual"],
    "forbid_question_marks": true, "case": "sentence | as_given",
    "one_idea": true, "never_add_claims": true, "numbers_verbatim": true,
    "forbidden_words": ["string"]
  },

  "preflight": [                                 // one entry per rule; a missing rule is off
    {"rule": "<preflight rule>", "severity": "fail | warn", "params": {}}
  ],

  "process": {"design_options": 1..2, "ask_mode": true, "design_note": true}
}
```

Validation (`design/validate.py`, deterministic) reports `DesignIssue`s: unknown token referenced by a role;
duplicate tokens or size keys; a required role, text role or region missing; a text-role family not in
`fonts.families`; a family with no font file for the needed weight (`font_missing`, error unless
`on_missing` is `fallback` and the fallback exists); a mode whose `logo_ground` has no uploaded logo
(`logo_missing`, a warning: the brand name is drawn as a wordmark in the logo's place until one is uploaded,
A132); `size.min > size.start`; text or highlight contrast against the ground below
3.0 (warning); no size marked default for a channel (warning); `default_size` unknown; an allowed visual with
options outside its bounds.

### The fixture expressed in the schema (illustration; lives only in tests)

The smallTech guidelines (`spec/reference/smalltech-brand-guidelines-v1.2.md`) map as follows. This is what a
correct extraction of that document looks like; the same content is the expected value in
`tests/fixtures/smalltech/`. None of it exists in `src/`.

| Guideline | Schema |
|---|---|
| Six named colours; dark and light mode extras (muted text, lines, empty dots, cards, border, neutral bars) | 13 `palette` entries: `gold-master #C9903C`, `terminal-ink #23201D`, `readme #F5F4F0`, `merged #6F7B4E`, `reverted #B5483A`, `pending #4F6B85`, `dark-muted #939290`, `dark-line #7B7977`, `dark-empty #423D37`, `light-muted #4F4D4A`, `light-card #FBFBF9`, `light-border #C4C3C0`, `light-neutral #C4BDB4` |
| Dark: ground Terminal Ink, text Readme, … | `modes.dark` = `{logo_ground: "dark", roles: {ground: terminal-ink, text: readme, muted_text: dark-muted, line: dark-line, empty_mark: dark-empty, highlight: gold-master, on_highlight: terminal-ink, positive_mark: merged, negative_mark: reverted, pending_mark: pending}}` |
| Light: ground Readme, text Terminal Ink, cards with 1.5 px border and 16 px radius, neutral bars | `modes.light` = `{logo_ground: "light", roles: {ground: readme, text: terminal-ink, muted_text: light-muted, card_ground: light-card, card_border: light-border, neutral_mark: light-neutral, highlight: gold-master, on_highlight: terminal-ink, …marks}}`; `shapes.card = {border_width_px: 1.5, radius_px: 16}` |
| Data-mark colours for data marks only, under 5% | `color_rules`: `roles_only_on` and `max_area_share 0.05` |
| Gold text on Readme only at display size; Terminal Ink on top of gold | `text_color_min_role` (highlight, mode light, headline and hero_number); `text_on_role` |
| No gradients, shadows, outlines, stock photos or other colours | `effects` all false; rule `approved_colors` |
| Montserrat only; never substitute silently | `fonts = {families: ["Montserrat"], on_missing: "fail"}` |
| Headlines ExtraBold at about −3% tracking, sentence case | `text_roles.headline = {weight: 800, tracking_em: -0.03, case: "sentence", max_lines: 3}` |
| Labels SemiBold, uppercase, wide tracking | `text_roles.label = {weight: 600, case: "upper", tracking_em: 0.14}` (0.14 is inferred from "wide") |
| Body Regular | `text_roles.body = {weight: 400}`; `footer`, `caption` 400 |
| Six sizes; tall formats stack, wide formats split | `sizes`: `linkedin_portrait 1080×1350 stack` (default for linkedin), `linkedin_square 1080×1080 stack`, `linkedin_landscape 1200×627 split`, `instagram_feed 1080×1350 stack` (default for instagram), `instagram_story 1080×1920 stack`, `x_landscape 1600×900 split` (default for x); `default_size: "linkedin_portrait"` |
| 48 px safe margin | `margins.safe_px = 48` |
| Anatomy: logo top centred, small-caps series label under it, never the tagline; headline left, 2-3 lines, one phrase in gold; one hero visual; source footer centred | `anatomy.regions` exactly as in the schema example above |
| Six visuals chosen from the content | `visuals.allowed` = the six types with the options shown above; `rules` all true, `max_hero_visuals: 1` |
| The changed bar in Merged or Gold Master; no-change is neutral, never green | `compare_bars.options.changed_roles = ["positive_mark", "highlight"]`, `unchanged_role = "neutral_mark"` |
| Logo: clear space and minimum size; never stretched, recoloured, cropped or redrawn; reversed version on dark | logo region `min_height_px` and `clear_space_ratio` (inferred numbers); the logo is always the uploaded file drawn in its own proportions; `modes.*.logo_ground`; rule `logo` |
| Copy rules | `copy_rules = {max_words: 35, forbid_question_marks: true, case: "sentence", one_idea: true, never_add_claims: true, numbers_verbatim: true}` |
| Preflight list | `preflight` = `canvas_size`, `safe_margin`, `fonts`, `logo`, `color_mode`, `approved_colors`, `contrast`, `numbers_match`, `source_footer`, `question_marks`, `anatomy`, `max_words`, `headline`, `text_fits`, `mark_share`, `effects`, `text_case`, `label_not_tagline`, `visual_allowed`, `render_clean`, all severity `fail` |
| Ask mode and platform; default LinkedIn portrait; two options; two-line note | `default_mode: null`, `process = {design_options: 2, ask_mode: true, design_note: true}` |

> **Assumed (A18):** where a guideline is qualitative ("wide tracking", "small", "about −3%"), extraction
> proposes a number and marks the field `inferred` with the quoted phrase, so the reviewer sees it was a
> judgement.

### On-image content: the specs

What the designer step writes and what a person edits. `contracts/specs.py`. Text only; no colours, fonts or
positions.

```jsonc
// SlideSpec: one picture that follows the anatomy
{
  "series_label": "string, <= 40 chars",
  "headline": "string, <= 140 chars",
  "highlight": ["phrase that occurs in the headline"],
  "visual": { "type": "<visual type>", "...": "fields of that type" },
  "footer": {"source": "string | null", "basis": "string | null"}
}
// visual fields
//   hero_number  {"value": "68%", "caption": "string"}
//   stat_rows    {"rows": [{"value": "68%", "percent": 68, "caption": "string"}]}
//   compare_bars {"bars": [{"label": "2025", "value_text": "41%", "value": 41}, {...}], "changed_index": 1,
//                 "changed_role": "one of the type's changed_roles", "moved": true, "axis_label": "string | null"}
//                 (moved = false: both bars are drawn in the type's unchanged_role and no arrow is drawn)
//   ranked_bars  {"bars": [{"label": "string", "value_text": "string", "value": 12.5}], "key_index": 0}
//   steps        {"steps": [{"title": "string", "detail": "string | null"}]}
//   quote        {"text": "string", "attribution": "string | null"}

// ImageSpec    = SlideSpec
// CarouselSpec = {"slides": [SlideSpec x 3-10]}
// VideoSpec    = {"scenes": [{"slide": SlideSpec, "hold_ms": 1500-6000}] (1-5 scenes),
//                 "motion": {"source": "llm | preset", "css": "string", "note": "string"}}
```

Deterministic spec checks before any render (`preflight/spec_check.py :: check_spec`, sharing its word, number
and case logic with the preflight rules): visual type is allowed;
row, bar and step counts within the type's options; every `highlight` phrase occurs in the headline and the
count is within the region's `highlight` bounds; `percent` equals the number in `value`; word count within
`copy_rules.max_words` over `max_words_parts`; no `?` when forbidden; no forbidden words; every number on the
image occurs in the source texts (`numbers_verbatim`); the series label is not the tagline.

> **Assumed (A11):** the word limit counts the headline and the hero visual's text. The series label and the
> source footer are not counted.

## Brand import

Goal: from documents, a website and (through Zer0) Drive and Figma, propose a `BrandProfile` and a
`DesignSystem` with a provenance entry per field group, for a person to review, edit and save.

### Steps (`brands/extract.py`, job `brand_extract`)

| Step | Kind | What happens | Bounds | On failure |
|---|---|---|---|---|
| `gather` | code | `ingest_pending`: fetch and parse each source to text; websites: the start page plus same-site links up to `CONTENT0_FETCH_MAX_PAGES`, with a harvest of colours (hex values in CSS, by frequency and where used) and font families | 200,000 characters per source; 15 s per fetch | One bad source is marked `failed` with a reason and skipped. Sources needing a connection are skipped and listed. No usable source at all: the job fails with `no_sources`. |
| `digest` (only when the usable text exceeds 60,000 characters) | LLM, fast | Windows of 20,000 characters, 3 windows per call: copy out, verbatim, every statement about the brand, its voice, audience, offerings, colours, type, layout, copy rules and checks, with the source id | at most 24 windows; the rest is cut with a visible note | Split-and-retry per window; a window that still fails is dropped with a note. |
| `profile` | LLM | One call: `BrandProfile` plus `evidence` (per field group: quote and source id) | 1 repair on invalid JSON or schema | Fails the job with `profile_failed`; nothing is saved. |
| `tokens` | LLM | One call: `palette`, `modes`, `default_mode`, `color_rules`, `effects`, `shapes`, `fonts`, `text_roles`, `sizes`, `default_size`, `margins`, with evidence. The website harvest is given as candidates, labelled as observed, not stated. | 1 repair | The proposal keeps the neutral defaults for the missing groups, each marked `default`, with an issue "could not be read from the sources". |
| `rules` | LLM | One call: `anatomy`, `visuals`, `copy_rules`, `preflight`, `process`, plus `unmapped` guidance, with evidence | 1 repair | As `tokens`. |
| `validate` | code, then at most one LLM repair | Merge over defaults; `validate_design_system`; verify evidence; resolve fonts against uploaded and bundled families. If there are `error` issues a model can fix (unknown token, missing role, out-of-range value), one `repair` call gets the document and the issue list. | 1 repair | Remaining issues are shown on the proposal; the person fixes them in the editor. Save is blocked only by `error` issues. |

`tokens` and `rules` run concurrently after `profile`. Splitting the design system in two keeps each reply well
inside the output limit.

### Provenance (`brands/provenance.py`)

- The model returns, per field group, a `quote` (verbatim) and a `source_id`.
- Code checks the quote occurs in that source's text (whitespace and case normalised). Verified: status
  `source`. Not found: status `inferred` with note "the quoted text was not found in the source".
- Groups the model filled without evidence: `inferred`. Groups left at defaults: `default`.
- Any group a person changes: `manual`.
- Refresh (re-run on demand, or when a source changed): a new proposal is compared with the current version.
  `changes` lists every differing group. Groups marked `manual` keep the person's value unless the person
  accepts the change for that group (A20).

> **Assumed (A19):** provenance is kept per editable group (one palette colour, one text role, the margins, one
> anatomy region, …), not per scalar.

### Sources by kind

| Kind | Phase 1 | With Zer0 |
|---|---|---|
| `paste`, `upload` (PDF, TXT, MD), `url` | real | same |
| `website` | real: static fetch of up to 8 pages, text plus colour and font harvest | same |
| `google_doc` | exists; state `needs_connection`; alternative offered | Phase 3: Drive export through a borrowed Google token; background refresh |
| `figma` | exists; state `needs_connection`; alternative offered | Phase 3: text of chosen frames through tools0. Phase 5: styles and variables (colours, text styles) through a lent Figma token, fed to `tokens` as stated values |

> **Assumed (A17):** website import reads static HTML and CSS only (no script execution) and does not download
> logos. Pages that need scripts or a login produce a warning on the source.

## Post production

`agent/pipeline.py :: run_production(ctx, requests, deps, report)`. A request is one post: brand, topic,
channels, format (or `auto`), creative direction and references. The pipeline takes a list so the weekly batch
(Phase 2) reuses it; the Phase 1 create flow sends one.

> **Assumed (A03):** one post per create run in Phase 1.

### State

```python
class PostState:                      # one per request, in memory for the run
    request: PostRequest; post_id: str; bundle: BrandBundle
    facts: list[Fact]                 # [K1..] knowledge hits, [R1..] references. Allowed facts = these plus what the person stated (topic, angle, notes, source, basis)
    examples: list[Example]; used_hooks: list[str]; warnings: list[str]
    plan: Plan | None
    captions: dict[Channel, CaptionDraft]
    format: Format; mode: str; size_keys: dict[str, list[Channel]]      # size key -> channels sharing it
    assets: list[AssetDraft]          # spec, design_note, renders, reports, status
    failed: ErrorInfo | None
class ProductionState: job_id: str; posts: list[PostState]; usage: Usage
```

### Steps

| Step | Kind | Unit and batch | Prompt | On failure |
|---|---|---|---|---|
| `context` | code | per post | — | A reference that cannot be read becomes a warning on the plan. No knowledge hit: the overview of the newest sources is used. No facts at all: prompts say "state no specific facts, numbers, customers or features". |
| `plan` | LLM, fast | 4 posts per call | `production/plan.md` | 1 repair, then split-and-retry per post. A post with no plan fails (`plan_failed`); other posts continue. |
| `draft` | LLM | 3 captions per call (a post's channels stay together) | `production/draft.md` | Truncated reply: no repair, split-and-retry per caption. A caption that still fails is recorded as a flag "could not be written for X: use Refine". A post with no caption at all fails (`draft_failed`). |
| `review` | LLM, fast | 3 captions per call | `production/review.md` | **Never fails the run.** Split-and-retry; captions whose review cannot complete are kept as written, score null, with the flag "The editor review did not complete for this caption: read it carefully before approving". |
| `checks` | code | per caption | — | Platform limits from `channels.py` (LinkedIn 3,000 characters; X 280; Instagram 2,200 and at most 30 hashtags) become flags. |
| `design` | LLM | image: 4 posts per call; carousel and video: 1 post per call | `design_image.md`, `design_carousel.md`, `design_video.md` | Output validated by schema and `check_spec`. Violations: one `design_fix.md` call with the numbered violations. Still invalid or the call fails: the asset is saved `failed` with the reason; captions and the post are kept. |
| `render` | code | per asset, per size | — | `RenderError` or `FontMissing`: the asset is `failed` with the code and hint. Other assets continue. |
| `motion` (video) | LLM + code | 1 call per video | `motion.md`, `motion_fix.md` | See "Motion video". Ends in the preset; never fails. |
| `preflight` | code, then at most `CONTENT0_DESIGN_FIX_ROUNDS` LLM rounds | per slide | `design_fix.md` | Failures a copy change can fix (`max_words`, `question_marks`, `text_fits`, `headline`, `numbers_match`, `text_case`) go back to the designer once with the failed rules and measurements; re-render; re-check. Whatever still fails is stored and shown per rule; the asset is `flagged`. Nothing is hidden and nothing blocks saving. |
| `save` | code | per post | — | Captions, assets, renditions, exports, revision 1 (`generated`), job result `{post_ids, failed}`. |

Concurrency: LLM calls within a step run through `gather_limited` with `CONTENT0_LLM_PARALLEL`; one browser per
job; renders are sequential within a job.

### What each prompt must do

- **`production/system.md`** (system message of every production call): senior in-house strategist and
  copywriter for the brand; the brand block (profile: voice, audience, do and don't, offerings, pillars,
  examples); write like the brand, not like an AI (no stock openings, no filler); state only facts that appear
  under FACTS with their ids; never invent numbers, customers, quotes, dates or features; reply with JSON only.
- **Direction block** (in plan, draft, design and refine prompts), in this precedence:
  1. explicit overrides (format, visual type, mode, sizes, slide count, duration, series label, source, basis):
     applied by code, the model is told they are fixed;
  2. the content head's `angle` and `notes`, quoted verbatim under "CREATIVE DIRECTION (follow this first)";
  3. learned brand notes (Phase 2), under "WHAT THIS TEAM PREFERS";
  4. brand defaults.
  Direction never overrides a brand rule. When they conflict (a question as headline where question marks are
  forbidden), the model follows the rule and reports the conflict; it is shown on the plan as
  `direction_conflicts`.
- **`plan.md`** → per post: `title`, `key_message`, `angle`, `audience_insight`, `format` and `format_reason`
  (when the request says `auto`), `facts_to_use` (ids), `attribution` (`source`, `basis`: copied from the facts
  or the direction, else null: never invented), `series_label` (from the direction, else the brand's series or
  pillars; never the tagline), `assumptions`, `gaps`, `direction_conflicts`.
- **`draft.md`** → per caption: `text` exactly as it would be published, `why` in one sentence. Platform rules
  included per channel. Fact ids are not printed in the text.
- **`review.md`** → per caption: `draft_score`, `unsupported_claims`, `revised` (when the score is below 8, a
  claim is unsupported or a platform rule is broken), `final_score`, `final_unsupported_claims`, `notes`.
  Remaining unsupported claims become flags "Unverified claim: …". A claim is unsupported only when it appears in neither
  the GIVEN FACTS block (the person's topic, angle, notes, source and basis: first-class facts) nor FACTS
  (knowledge hits and references); every production prompt carries both blocks (`blocks.known_facts`).
- **`design_image.md`** → per post: `options` (as many as allowed, see below), each `{spec: ImageSpec, note}`.
  Inputs: the plan, the final captions, the facts, the brand's allowed visuals with their `when` sentences and
  options, the anatomy's text regions with limits, the copy rules. Instructions: use the supplied text, trim or
  split to fit, add no claims or data; choose the visual from the content; chart only numbers given in the copy;
  one idea; `note` = two lines: the layout choice and why, and anything changed.
- **`design_carousel.md`** → `{slides: [SlideSpec], note}`: a cover, content slides that each carry one point,
  a closing slide; every slide follows the anatomy and the copy rules on its own.
- **`design_video.md`** → `{scenes: [{slide, hold_ms}], note}`: a storyboard of 1-5 scenes that build one idea;
  each scene is a complete on-brand picture.
- **`design_fix.md`** → the previous spec plus numbered violations with measurements ("headline is 4 lines at
  the minimum size, limit 3"; "41 words, limit 35"; "number 72% is not in the copy"): return the full corrected
  spec, change only what is needed.

> **Assumed (A04):** with format `auto`, the plan chooses between a single image and a carousel (a sequence of
> three or more points, or long source material). Video is produced only when requested.

> **Assumed (A05):** single images get `process.design_options` options, at most 2, differing in visual type or
> content emphasis and never in brand; option 0 is selected until the person picks. A forced visual type gives
> one option. Carousels and videos get one.

> **Assumed (A06):** each chosen channel gets its size from the direction, else the design system's default for
> that channel, else `default_size`. Sizes with equal width and height are rendered once and shared.

Mode: the direction's mode, else `default_mode`, else the first mode listed (said in the design note). When
`process.ask_mode` is true the web form makes the person choose.

### Rendering and preflight inside the pipeline

For each asset and size: `RenderSession.render_image | render_carousel | render_video`, then `run_preflight`
per slide with `PreflightContext(source_texts = captions + topic + direction notes + fact texts)`. Rule
semantics are in `capabilities/preflight.md`. The preflight step is the same code for the create flow, manual
edits, refines and restores.

## Carousels

A carousel is 3-10 slides (A07), each a full `SlideSpec`. The designer step writes all slides in one call (one
artifact group, one bounded reply: at most 10 small objects). Each slide is rendered and preflighted on its own;
the carousel's status is `flagged` if any slide fails a rule. Exports: one PNG per slide per size, and a PDF of
the slides for LinkedIn document posts. Editing one slide re-renders only that slide.

## Motion video

The engine from the animation lab (storyboard → HTML animation → render check in a real browser → bounded fix
loop → export) is absorbed with one change: **the model does not write the document.** Code builds it from the
design system; the model writes only how its parts move.

1. **Storyboard** (`design_video.md`): 1-5 scenes, each a `SlideSpec` plus `hold_ms`. Validated like any slide.
2. **Document** (`render/document.py`, code): all scenes in one page, each scene the same DOM a still would
   have. Every element carries `data-scene`, `data-part` (and `data-item` for rows, bars, dots, steps). Each
   scene has `--t0` (its start in ms). Code writes the scene timeline itself: a scene is visible from its start,
   gets `INTRO_MS = 1400` for its parts to arrive, holds for `hold_ms`, and (except the last) fades out over
   300 ms. Total length is clamped to 6-20 s by scaling the holds (A08).
3. **Motion** (`motion.md`): input is the scene outline (parts and items per scene with their kind: text,
   number, bar, dot row, rule, card, logo; start times). Output `{css, note}`: `@keyframes` and animation rules.
4. **Validate** (`render/motion.py :: validate_motion_css`, code): allow-list.
   - at-rules: `@keyframes` only; size at most 8 KB;
   - selectors: `[data-scene="n"] [data-part="…"]`, optionally with `[data-item="k"]` or `:nth-child(k)`;
   - in rules: `animation` and `animation-*`, `transform-origin`, and the starting values of `opacity`,
     `transform`, `clip-path`;
   - in keyframes: `opacity`, `transform`, `clip-path`, `stroke-dashoffset`;
   - delays must be `calc(var(--t0) + <n>ms)` with the animation ending inside the intro window; iteration count
     1; fill mode `both`;
   - never: colours, fonts, sizes, positions, `content`, `url(`, `@import`, `!important`, other variables.
5. **Render check** (`render/video.py`, real browser, time-stepped): no console or page errors; each scene shows
   motion (the frame at its start differs from its hold frame in at least 1% of pixels, else `static`); each
   scene's hold frame equals the still render of that scene (at most 0.1% of pixels differ by more than 8/255,
   else `final_state_differs`). The second check is what makes a video as on-brand as an image: wherever the
   motion goes, it must land on the composition that passes preflight.
6. **Fix loop**: issues go to `motion_fix.md` with the CSS and the numbered issues; at most
   `CONTENT0_MOTION_FIX_ATTEMPTS` rounds.
7. **Fallback**: if no attempt passes, `preset_motion(spec)` (a staggered rise and fade per part, written by
   code) is used. The asset is `flagged` with the note "Default motion was used". A video is always delivered
   when the stills render.
8. **Preflight**: every scene's hold frame is checked like a still (`kind = "video_scene"`), plus rule `motion`
   (the render check result).
9. **Export** (`render/export.py`): frames captured at `CONTENT0_VIDEO_FPS` by stepping time; ffmpeg writes MP4
   (H.264, yuv420p, faststart, no audio) and GIF (`CONTENT0_GIF_WIDTH` wide, `CONTENT0_GIF_FPS`, palette pass);
   the poster is the last scene's hold frame; the HTML is stored for re-export.

> **Assumed (A27):** motion is CSS animation only, written by the model as a style block over a document built
> by code. No scripts in the page besides the renderer's own fit and collect scripts.

> **Assumed (A09):** H.264 needs even dimensions. A size with an odd width or height (for example 1200×627) is
> exported as video with one pixel of padding in the ground colour; the rendition says so in `notes`, and
> `canvas_size` accepts exactly that case for video. Stills are always the exact size.

## Refine, edit and creative-direction overrides

| Action | LLM | What runs |
|---|---|---|
| Edit a caption by hand | no | platform checks → revision `edit` |
| Edit on-image text or data, change mode or size (override) | no | schema validation (invalid: refused) → `check_spec` violations shown to the person, not blocking → render → preflight → revision `rerender` |
| Refine captions by instruction (one channel or all) | `refine_caption.md`: current text, instruction, facts (fresh search over text + instruction), examples, platform rules → `{text, change_note, score}` per caption | checks → revision `refine` |
| Refine or redesign the asset by instruction ("make it a ranked chart", "lead with the 68%") | `refine_design.md`: current spec, instruction, captions, facts, allowed visuals, copy rules → full spec + note; for a video also new motion | `check_spec` (one fix round) → render → (motion) → preflight → revision `redesign` |
| Change the direction and regenerate (new angle, notes, format) | the full production pipeline for this post with the updated direction | revision `generated`; earlier content stays in the history |
| Restore a revision | no | captions restored; specs restored and re-rendered → revision `restore` |

Quick instructions (`shorter`, `punchier`, `proof`, `cta`, `less_salesy`, `story`) are fixed sentences kept in
`prompts/production/quick_instructions.md`, ported from the current app. A refine that fails leaves the post
exactly as it was and the job reports the reason.

## Weekly planning (Phase 2)

Job `weekly_batch` per brand, on demand and on the tenant's weekly schedule.

| Step | Kind | What happens | On failure |
|---|---|---|---|
| `collect` | code | Open slots of the coming week from the cadence rules; themes in effect; the idea backlog (pinned first); the last 90 days of posts (topics, pillars, hooks, formats); new property items not yet repurposed; company activity from the `ActivityProvider`; learned notes | A provider that is not connected contributes nothing and is named in the batch summary. |
| `coverage` | code | Coverage matrix: pillar × channel × format over 30 and 90 days against the profile's pillar shares and the cadence; gaps = cells below target | — |
| `candidates` | LLM | Topic candidates, 2 per open slot, in batches of 4 slots: each with topic, pillar, why now, source refs (idea id, property item id, activity id, knowledge hit), suggested format | Split-and-retry; slots without a candidate stay open. |
| `rank` | code | Score = pinned idea (always in) + gap weight + backlog priority + freshness of the source − similarity to the last 30 days of hooks; no two posts on one topic in a week | — |
| `assign` | code | Best candidate per slot, respecting each slot's channel and format; the runner-up is kept as an alternative | — |
| curation | person (admin) | Accept, swap for the alternative or any backlog idea, edit the topic, add creative direction per slot, skip | Nothing is produced until the content head confirms. |
| `produce` | LLM pipeline | `run_production` over the accepted slots, 3-4 posts per call as above; posts land in `draft`, linked to their slots | Per-post failures are shown on the slot; the rest continue. |

> **Assumed (A73):** a batch covers the open slots of its week that start after the run (made from the cadence
> first, A65) plus the slots it proposed earlier; proposing again reuses the week's batch and forgets its earlier
> proposal while no item has a post. A slot whose topic was set by hand on the calendar is carried as `accepted`
> (choice `custom`, note "The topic was set on the calendar.") and is not asked about; its topic and idea count as
> taken for the week. An idea held by another slot that is not produced yet, a `used` and a `dismissed` idea are
> never offered to the model.

> **Assumed (A74):** every open pinned idea is in the week. A pinned idea the model did not propose enters with its
> own text as the topic and the idea as origin; it goes on the free fitting slot where it scores best (a slot the
> model answered before one it did not), else it displaces the lowest-scoring choice that is not pinned, which
> stays on that slot as its alternative when nothing better is left. A slot the model did not answer stays open
> unless a pinned idea needs it.

> **Assumed (A75):** the score of a candidate on a slot = 100 for a pinned idea + 3 x the missing share of its
> coverage cell (pillar, the slot's channel, the format it would count as: `auto` counts as image; mean of the 30
> and 90 day gaps, 0..1) + backlog priority (high 1, normal 0.6, low 0.2; a property item or activity 0.6, the
> strategy 0.3) + freshness 0..1 (an idea's age over 90 days, an item's over 60, activity 1, strategy 0.2) - 2 x
> its largest word overlap with the topics and openings of the last 30 days' posts, + 0.5 when it serves the
> slot's pillar and + 0.3 the pillar of the theme in effect. Two topics are one topic when their words are the
> same or their content words overlap by 80% (Jaccard); no two items of a week share a topic or an idea, so no two
> share a pillar-and-topic pair. The alternative is the slot's own next candidate, else the best unused one of
> another slot. The format to produce is the slot's when fixed; on an `auto` slot the suggestion when it is image
> or carousel, else `auto` (video only when the slot or the person asks).

> **Assumed (A76):** candidates are asked for 4 slots per call (output budget 6000 tokens), 2 per slot; JSON is
> repaired once; a call that is still unusable, cut off, unavailable or that leaves a slot without a usable
> candidate is asked again slot by slot, once (at most 1 + 4 calls per group); a slot whose own call fails stays
> open with "No candidate: the model did not answer for this slot (reason)." A rejected key or a missing
> configuration fails the job and the batch (`failed`). Code checks every source id against what the model was
> shown and drops a candidate that names another; a pillar that is not one of the profile's is replaced by the
> slot's pillar or none. Company activity is the provider's last 14 days, at most 20 items, shown as `A1..` with
> the provider's id as the origin id; a provider that is not connected is named "Company activity was not
> connected."; one that fails, "Company activity could not be read." Either way the proposal stands.

> **Assumed (A77):** curation is stored on the item and mirrored on the calendar slot (`accepted` with the topic,
> idea and direction; `skipped`; back to `proposed` on reset). `direct` alone leaves the decision pending;
> `accept` with no earlier choice takes the candidate; `rewrite` keeps the idea of the topic it rewrites (the idea
> is marked used when the post is made). A produced item's state is read from its post: a post with a saved
> revision is `produced`; a post whose `produce_post` run ended without one is `failed`, with the reason from the
> job's per-post failures (else the job's error), shown on the item and on the calendar slot. Producing the item
> again is the retry: the failed post (which holds nothing) is deleted and a new draft takes the slot.


## Repurposing and gap spotting (Phase 2)

- **Properties** are ingested by code (sitemap, RSS, URL; pasted or imported post history). Each item's text is
  indexed like a source, so "what was already said" is part of every plan's context.
- **Repurpose** (job `repurpose_item`): `atomise.md` reads one long item (in windows of 20,000 characters, 3 per
  call) and returns post candidates, each with the point, the supporting passage quoted verbatim, and a
  suggested format (carousel for a sequence, image for a number, video on request). The person picks; picked
  candidates become ideas or go straight to `run_production` with the item as the only fact source.
- **Gap spotting**: the coverage matrix is code. One `gaps.md` call turns the largest gaps into at most 5
  suggested ideas with reasons; they enter the backlog as source `gap` and wait for the content head.

> **Assumed (A69):** property items are indexed in their own table (`property_item_chunk`, chunked and termed
> like `knowledge_chunk`); `properties.context.already_said` searches it with the post's topic, angle and notes,
> and production adds the best passages (at most 3, never from the post's own item) as facts `[S1..]` after the
> references, under a FACTS heading that says to build on them and not repeat them; the plan lists their items
> as `already_said`. A post made from a property item takes the item's passages as facts `[P1..]` instead of
> knowledge hits (its only fact source; references still count); an item without readable text falls back to
> the knowledge with a warning on the plan. Both hooks are read in `agent/steps/context.py`; with nothing
> returned, every prompt is exactly the Phase 1 prompt.

## Learning (Phase 2 on)

- **From approvals:** approved and published posts are the examples in every prompt (newest first, per channel);
  their opening lines are the "already used" list.
- **From edits:** pairs of (agent version, approved version) and refine instructions are summarised by
  `learn.md` (weekly, at most 30 pairs per call) into `brand_memory` notes: short statements with their
  evidence ("Headlines are cut to one clause before approval: 7 of 9 posts"). Notes are visible on the brand
  page; the content head can edit, switch off or delete each one (A55). Only enabled notes reach prompts. Production
  reads them through `agent/learning/notes.py` (`enabled_notes`, `approved_examples`, `used_openings`;
  `architecture.md` › Internal interfaces › Phase 2).
- **From performance (Phase 4):** the numbers recorded per post (typed in, imported by CSV, or supplied through
  the one `PerformanceSource` interface; never read from a network's API by content0) are aggregated by code
  (by pillar, format, visual type, channel, length band). `what_works.md` writes at most 5 notes from the aggregates; they enter `brand_memory`
  as kind `what_works` and inform candidate ranking and the plan.
- Learning never changes the design system or the brand rules. Those change only by a person saving a version.

> **Assumed (A100):** approved examples are captions of `approved` posts (Phase 4 adds `published`) on the
> requested channels; the channels share the limit in turn (newest of each channel, then the next newest of
> each) and the result is newest first by approval time. The "already used" openings are the first non-empty
> line of each caption of the posts approved in the last 30 days (cut at the first sentence end when longer than
> 140 characters), once each, at most 20. Enabled notes reach prompts as their text only (the evidence stays on
> the brand page).

> **Assumed (A101):** a pair is one post approved since the start of the brand's last succeeded `learn_notes`
> run: the newest `generated` revision before the approving `status` revision against that revision (the
> captions whose text differs and the headlines of the selected visual when they differ), plus the instructions
> of its succeeded `refine_post` jobs; a post with none of these is no pair but counts in the evidence total.
> The model names the pairs that show each note; code keeps only names of pairs in that call and computes
> `count` (those posts) and `total` (approved posts looked at in the run), so "7 of 9 posts" is counted, not
> written by the model. A new note needs at least 2 posts. A note learned again (the id the model names, the same
> words, or 80% word overlap) only adds evidence (counts and totals add up across runs); an `edited` or switched
> off note is left exactly as it is and its restatement is dropped. A deleted note is forgotten and may be
> learned again; to keep a preference out, switch it off.

> **Assumed (A102):** one run looks at the newest 120 approved posts and sends at most 90 pairs (three calls of
> 30), each call writing at most 5 notes; a run adds at most 10 notes and a brand keeps at most 60 learned notes.
> A call that is unusable after the one JSON repair, or cut off, is split in two and asked again, at most twice
> (30, 15, 8); a part that still fails is left out and counted on the step. When every part fails the job fails
> with the model's reason and "The existing notes were not changed."; nothing is written before the model has
> answered. A run with no pair succeeds without a model call.

> **Assumed (A103):** "learn now" needs an admin (the route); `start_learning` itself asks for editor because the
> weekly tick runs as `system` with the editor role. It answers 404 for an archived brand, then 409 `conflict`
> while a `learn_notes` job of the brand is queued or running or when it has no approved post, then 409
> `llm_not_configured`.

## Finalize

Every job ends with a result on the job row and a final state on its subject:

- `brand_extract` → `{proposal_id}`; the proposal is `ready`. Nothing is brand truth until a person saves.
- `produce_post` → `{post_ids, failed: [{post_id, code, message}]}`; each post is `draft` with captions, assets,
  per-slide preflight reports and revision 1. A post whose every step failed is kept with its error so the
  person can retry.
- `refine_post`, `render_post` → `{post_id, revision}`.

Token usage is written to the job (`usage`) and the ledger (`llm_call`) on every call.

## Error handling summary

| Failure | Handling | The person sees |
|---|---|---|
| Gateway not configured | job fails at once, `llm_not_configured` | the hint naming the three `.env` variables |
| 401 / 403 | `LLMAuthError`, no retry | "The LLM gateway rejected the key. Check CONTENT0_LLM_API_KEY." |
| 429, 5xx, timeout | adapter retries 1 s, 2 s, 4 s, then `LLMUnavailable` | the step fails or degrades as in the step tables |
| Reply cut off | `LLMTruncated`: no repair; split the batch | nothing, when the split succeeds |
| Invalid JSON or schema | one repair call, then split, then the step's degrade rule | a flag or a failed asset with the reason |
| Review cannot complete | captions kept, flagged | "The editor review did not complete…" |
| Spec breaks a brand rule after the fix round | asset `flagged`, rule failures listed | red rows in the preflight panel |
| Motion never passes | preset motion | "Default motion was used" |
| Browser or ffmpeg missing | asset `failed` (`render_failed` / `video_unavailable`) | the reason and what to install |
| Required font missing | `font_missing`; nothing rendered | "`<family>` is required by this brand and has no font file. Upload it or pick a bundled font." (the family name comes from the design system) |
| Cancel | stops at the next step boundary | steps after it stay pending; partial work is not saved |

## Assembly (pseudocode)

```python
async def run_production(ctx, requests, *, deps, report):
    st = init_state(ctx, requests)                       # load_bundle per brand; post rows already exist
    report.declare(steps_for(st))                        # context, plan, draft, review, design, render, [motion], preflight, save

    report.start("context")
    for p in st.posts: await gather_context(ctx, p, deps)                 # search, examples, references
    report.done("context", summary(st))

    report.start("plan")
    await run_batched(plan_batch, alive(st), size=4, on_fail=mark_failed("plan_failed"))
    resolve_format_mode_sizes(st)                                          # direction > plan > brand defaults
    report.done("plan", ...)

    report.start("draft")
    await run_batched(draft_batch, captions(st), size=3, on_fail=flag_missing_caption)
    report.done("draft", ...)

    report.start("review")
    await run_batched(review_batch, captions(st), size=3, on_fail=keep_unreviewed)     # never raises LLM errors
    apply_platform_checks(st)
    report.done("review", ...)

    report.start("design")
    await run_batched(design_batch, alive(st), size=design_batch_size, on_fail=asset_failed)
    for a in assets(st):
        violations = check_spec(a)
        if violations: await design_fix(a, violations)                     # one round; else asset_failed
    report.done("design", ...)

    async with deps.engine.open(ctx) as rs:
        report.start("render")
        for a in ready(assets(st)): await render_asset(rs, a)              # per size; RenderError -> asset_failed
        report.done("render", ...)

        if any_video(st):
            report.start("motion")
            for a in videos(st): await motion_loop(rs, a, deps)            # llm -> validate -> check -> fix<=N -> preset
            report.done("motion", ...)

        report.start("preflight")
        for a in rendered(assets(st)):
            preflight_asset(a)
            for _ in range(deps.settings.design_fix_rounds):
                failures = fixable(a)
                if not failures: break
                if await design_fix(a, failures): await render_asset(rs, a); preflight_asset(a)
            a.status = "ready" if a.passed and not a.default_motion else "flagged"
        report.done("preflight", ...)

        if any_video(st):
            for a in videos(st): await export_video(rs, a, deps)           # frames -> mp4, gif, poster

    report.start("save")
    for p in st.posts: persist(ctx, p)                                      # captions, assets, renditions, exports, revision 1
    report.done("save", ...)
    return result(st)
```

`run_batched(fn, items, size, on_fail)` = `batches` + `gather_limited` + `with_split_retry` ported from
`app/agent.py`: run the batch; on `LLMError` retry each item alone; items that still fail go to `on_fail`;
exceptions that are not `LLMError` propagate.

## Phase mapping

- **Scaffold:** LLM port, JSON tools, job runner, step reporter, contracts, fake LLM. The handlers exist as
  stubs, so the agentic skeleton is wired from the first commit.
- **Phase 1:** brand import (all steps; Drive and Figma as clean "needs a connection"), production for image,
  carousel and video, preflight, refine, edit, overrides. Real and tested live.
- **Phase 2:** weekly planning, repurposing, gap spotting, learning from approvals and edits.
- **Phase 3:** MCP tools; Drive and Figma text through Zer0; company activity in planning.
- **Phase 4:** learning from performance. Publishing itself has no AI step: the ready-to-post pack (Phase 1),
  scheduling, "mark as published" and the hand-off to the `Publisher` interface are plain code.
