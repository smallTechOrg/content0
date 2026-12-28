# content0 brief (2026-12-20, agreed with the product owner)

Target: Linear SMA-253 "MVP for content0: build a version which is usable for basic content automation" (project Zer0).
The owner wants to be hands-off: decide, record decisions as `Assumed:`, and keep building.

## What content0 is
A multi-tenant content operations product in smallTech's Zer0 stack. It is where a tenant plans, produces, approves,
publishes and measures its social content. It must suit a solo founder who is their own content head, and scale to a
medium business or enterprise where a content head oversees a team's production at high volume.

## Principles (binding)
1. **Standalone and complete.** content0 owns its own brand profile, design system, calendar, library and approvals.
   Nothing is hardcoded for any tenant (not for smallTech either: its guidelines are only a test fixture and demo input).
2. **Zer0 is a convenience, not a dependency.** Zer0 is the master of sign-in, tenants, roles, integrations and
   external access. When a tenant has Zer0 connections (Google Drive, Figma, later social networks), content0 borrows
   them to set the client up fast and keep things fresh. Without them the same work is done by hand, upload or paste.
   Keep the boundary clean: pluggable providers behind interfaces; the core never knows where data came from.
3. **Multi-tenant from the start.** Tenant = Zer0 tenant slug. smallTech is the first tenant; outside clients follow
   within months. No request may read or write another tenant's data. Files are namespaced per tenant.
4. **Posts that stand out.** The agent proposes; the content head's creativity leads: per-post creative direction,
   references and overrides are first-class.
5. **Start clean, reuse parts.** New structure designed for the above; reuse what works from the existing app
   (agent pipeline with batching and split-retry, editor review, knowledge search, graphics text fitting, preflight
   ideas, tests and the real-browser smoke approach).

## Who uses it and where
- content0 web app (setup, calendar, production, review, approval, library, performance).
- Slack through Zer0 and Claude through Zer0 (MCP tools).
- Roles follow Zer0 (viewer / editor / admin); the content head is the admin: owns brand setup and calendar, gives
  creative direction, gives final approval. In a small tenant one person holds every role.

## Scope of the MVP
- **Brand setup by import, flexible:** from documents (Drive via Zer0, upload, paste, URL), from Figma (via Zer0, or
  tools0 while the Figma connection still lives there), from the tenant's website, and by hand. An extraction step
  proposes a structured brand profile and a data-driven design system (palette roles, modes, fonts and weights per
  text role, sizes per platform, margins, layout anatomy, allowed visual types, copy rules, preflight rules); a person
  reviews, edits and saves; provenance per field; refresh on demand.
- **Channels:** LinkedIn company page, X, Instagram.
- **Formats:** single image post, carousel (multi-slide), short motion video (on-brand motion graphic exported as
  MP4/GIF, built on the prompt → looping HTML animation engine from /Users/sai/workspace/lab/0shot-demo), with captions.
- **Renderer and preflight driven entirely by the brand's design system.**
- **Calendar inside content0** (it replaces the team's Google Sheet): themes, cadence, slots, backlog of ideas,
  status per item. A weekly batch proposes the coming week's posts.
- **Topic sources:** the brand's strategy and past posts; company activity through Zer0's agents; ideas people add;
  all curated by the content head.
- **Workflow:** draft → review → final approval → scheduled → published.
- **Publishing (updated 2026-12-24, SMA-253):** no per-network API integrations of our own (the LinkedIn Community
  Management API route was dropped, A221). Two modes:
  1. through the posting service **Zernio** (formerly Late) behind the one `Publisher` interface: one OAuth connection
     per page; text, images, PDF document carousels and video; schedule, edit, delete; webhooks for the result.
     Ayrshare is the fallback provider behind the same interface;
  2. the **ready-to-post pack** for every approved post (caption, hashtags, assets to download, one-click copy, "mark
     as published" with the live URL): the state with no service connected, and the fallback whenever a hand-off fails.
  Settings: `CONTENT0_ZERNIO_API_KEY` (deployment-wide) or a per-tenant key stored encrypted;
  `CONTENT0_AYRSHARE_API_KEY` is a placeholder. scraper0 (SMA-187) is not the posting route.
- **Performance and reading:** Zernio reads every post on the page, including ones not made through it, with
  per-post numbers, through the existing `PerformanceSource` interface. Manual entry and CSV stay. scraper0's
  `recent_activity` is at most an optional extra reader.
- **Properties:** keep a tab on the tenant's properties (website, blog, social accounts): know what was already said,
  repurpose long content into posts and carousels, track performance, spot gaps in coverage.
- **Zer0 agent standard:** `/health`, `CONTENT0_*` settings, sign-in only through Zer0 (no-login only on a developer
  machine), `POST /mcp` with identity verification and role checks, token exchange to borrow connections, LLM through router0.

## Build order
1. Brand setup + great posts (image, carousel, motion video) in the web app, local developer mode.
2. Calendar, backlog, weekly batch, review and approval flow, properties.
3. Zer0 wiring: sign-in, tenants from identity, MCP tools, borrowed Drive/Figma.
4. Publishing connectors and performance.
5. Cross-repo: zer0 (registry entry, Figma as a lendable connection; social networks connect through Zernio, not
   Zer0), infra (secrets, service),
   deploy files here. The owner approved working in those repos as needed.

## Technical base
Assumed: match the Zer0 stack's Python agents (scraper0, sales0): Python, FastAPI, SQLAlchemy + Alembic, Postgres in
production and SQLite on a laptop, a background job runner, LLM through router0 (the working key is already in
`.env` as `CONTENT0_LLM_*`; never open or print `.env`).

## Reference material
- Zer0 agent standard and identity contract: /Users/sai/workspace/code/zer0/spec/agent-standard.md, spec/identity.md
- Reference agents: /Users/sai/workspace/code/web-scraper (scraper0), /Users/sai/workspace/code/sales0
- Borrowing Google from Zer0: /Users/sai/workspace/code/sales0/src/sales0/integrations/gmail/zer0.py
- Figma today lives in tools0: /Users/sai/workspace/code/tools0/src/main/java/com/tools0/source/figma/
- Animation engine to absorb: /Users/sai/workspace/lab/0shot-demo
- Demo/test input: `spec/reference/smalltech-brand-guidelines-v1.2.md`; logo files in
  /Users/sai/workspace/code/smalltech-website/code/public/ (`logo-smalltech.svg`, `logo-smalltech-reversed.svg`)
