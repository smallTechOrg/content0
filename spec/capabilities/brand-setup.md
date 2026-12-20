# Capability: Brand setup by import

## What It Does
Turns a tenant's own material (documents, a website, and through Zer0 Drive files and Figma) into a structured
brand profile and a data-driven design system that a person reviews, edits and saves, with the origin of every
field shown and a refresh on demand.

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| Brand name | text, 1-80 characters | person | yes |
| Pasted text | title + text | person | at least one source, or setup by hand |
| Uploaded document | PDF, TXT or MD, up to 20 MB | person | |
| Link | one page, or a whole website (start page plus up to 8 pages of the same site) | person | |
| Google Doc link | link | person; read through a Zer0 Google connection | |
| Figma link | link | person; read through Zer0 | |
| Font files | TTF, OTF, WOFF2; or a bundled font chosen by name | admin | every family the design system names |
| Logos | SVG or PNG; one for light grounds, one for dark grounds | admin | one per ground that a mode uses |
| Edits to the proposal | form values | editor or admin | no |

## Outputs
| Output | Type | Destination |
|---|---|---|
| Proposal: brand profile, design system, provenance per field group, issues, guidance that could not be expressed, sources skipped | structured data | review screens |
| Brand version (numbered, immutable) | profile + design system + provenance + note | the brand; used by every post made after it |
| Knowledge index of the sources | searchable text chunks | production and planning |
| Readiness checklist | version saved, fonts present, logos present, no blocking issue | brand page, create form |
| Sample preview image with its check results | PNG + check list | design-system review |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| Web pages | fetch pages and style sheets of a link or website | that source is marked failed with a plain reason; the others continue |
| LLM | read the sources and propose profile, design tokens and rules | profile cannot be produced: extraction fails with a retry; tokens or rules cannot be produced: neutral defaults marked "Default" with an issue |
| Zer0 (Google, Figma) | borrow access to read a document or design file | the source stays "Needs a Zer0 connection" with the alternative; nothing fails |
| Headless browser | render the preview | preview shows the reason; saving is not blocked by a preview failure |

## Business Rules
- Nothing is brand truth until a person saves. Extraction only proposes.
- Setup also works fully by hand: every field can be typed in starting from neutral defaults.
- The design system covers: palette with named colours, modes mapping roles to colours, colour rules, fonts and
  weights per text role, sizes per platform with a default per channel, margins, the layout anatomy, allowed
  visual types with when to use each, copy rules, preflight rules, and process defaults (`agent.md`).
- Provenance per field group is one of: From source (with the quoted passage and the source, verified to occur
  in the source text), Inferred (a judgement, for example a number proposed for a qualitative phrase), Default
  (nothing in the sources), Edited (changed by a person).
- Refresh re-reads the sources and shows a diff against the current version. Fields a person edited keep their
  value unless the person takes the new one.
- Saving is blocked only by errors (a role pointing at a colour that does not exist, a required font with no
  file while the policy is to never substitute, a mode with no logo for its ground). Warnings are shown and do
  not block.
- Fonts used for rendering are real font files: uploaded by the tenant, or one of the bundled open-licence
  families chosen by name. When the design system names a bundled family it is attached on save.
- Guidance the schema cannot express is listed for the reviewer, not dropped silently.
- A Google Doc or Figma source without a connection is a normal, visible state with a way forward (upload the
  export, paste the text).
- Only admins save versions, upload fonts and logos, and restore versions. Editors add sources, run extraction
  and prepare edits.
- Every version is kept; any earlier version can be restored as a new version.

> **Assumed (A21):** the bundled fonts are Montserrat, Inter, Poppins, Source Sans 3, Lora and Playfair Display,
> each under the SIL Open Font License 1.1, shipped with its licence file.

> **Assumed (A22):** when the sources say nothing about missing fonts, the policy is "stop and flag", never a
> silent substitute.

> **Assumed (A43):** uploads are limited to 20 MB each; SVG logos are cleaned of scripts and external
> references on upload.

## Success Criteria
- [ ] Creating a brand, uploading a guidelines document and running extraction yields a proposal whose palette
      contains every colour the document lists as a hex value, each marked "From source" with a quote that
      occurs in the document.
- [ ] From the smallTech guidelines fixture the saved design system has: the listed hex values; exactly one font
      family; weights 800, 600 and 400 for headline, label and body; a 48 px safe margin; the six listed sizes
      with exact dimensions; the six visual types; a 35-word limit; question marks forbidden; a footer template
      starting "Source:".
- [ ] A design system naming a bundled family gets that family attached on save, and a preview renders with it.
- [ ] A design system naming a family with no file and policy "stop and flag" cannot be saved; the issue names
      the family.
- [ ] A mode whose ground has no uploaded logo blocks saving with an issue naming the ground.
- [ ] Adding a Google Doc or Figma link without a connection returns a source in state "Needs a Zer0
      connection" with an alternative, and extraction over the remaining sources succeeds and lists it as skipped.
- [ ] A website source with an unreachable start page is marked failed with a reason; extraction over other
      sources still succeeds.
- [ ] Editing a field and saving marks it "Edited"; a later refresh proposes the source's value as a change and
      keeps the edited value until accepted.
- [ ] Restoring version 1 creates version N+1 with version 1's content.
- [ ] A brand of tenant `alpha` is not listed, readable, searchable or usable by tenant `beta`.
