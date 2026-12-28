# Capability: Zer0 integration (Phase 3; registry entry and deploy in Phase 5)

## What It Does
Makes content0 a standard Zer0 agent: people sign in only through Zer0, the tenant and role come from the
verified identity, Slack and Claude reach content0's tools through Zer0, and content0 borrows the tenant's
connections (Google Drive, Figma) instead of holding keys. Zer0 lends no social-network connections and
content0 asks for none (A60).

The contracts are Zer0's and are not restated here: `/Users/sai/workspace/code/zer0/spec/agent-standard.md` and
`/Users/sai/workspace/code/zer0/spec/identity.md` (contract A: identity on MCP calls; B: web sign-in; C: token
exchange and borrowed connections; E: Google connections and background jobs).

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| Sign-in | OIDC authorization code with PKCE, client `content0` | Zer0 | yes outside a developer machine |
| ID token | `sub`, `email`, `name`, `tenant`, `roles` for content0, `nonce` | Zer0 | yes |
| MCP call | bearer token plus `X-Zer0-Identity` | Zer0 (from Slack or Claude) | per call |
| Borrowed access | token exchange for `google` (and, from Phase 5, `figma`); no other audience | Zer0 | when a connection is used |
| Identity for another agent | token exchange with an audience and scopes | Zer0 | for company activity and Figma text through tools0 |

## Outputs
| Output | Type | Destination |
|---|---|---|
| content0 session | own cookie, own lifetime (12 hours), own logout | browser |
| Tenant context | tenant slug, person, role | every request, tool call and job |
| `GET /health` | `{status, version}` | Zer0 registry page, uptime checks |
| MCP tools (below) | results with `total`, `truncated` and a `url` per item | Slack and Claude through Zer0 |
| Connection states | connected, not connected (with what to do), unavailable | connections screen, source lists |
| Refreshed sources | brand sources kept current from Drive | brand setup |
| Company activity | recent items from other agents | weekly planning |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| Zer0 discovery and keys | fetch and cache (at most an hour), refetch once on an unknown key id | sign-in shows "Zer0 could not be reached. Try again shortly."; MCP calls are refused with a plain reason |
| Zer0 token endpoint | redeem the code; exchange for a delegation at sign-in; exchange for a Google token or another agent's identity | the feature that needed it shows Zer0's sentence (for example "Google is not connected for this organisation") and its alternative; nothing else is affected |
| Google Drive | export a document or read a file | the source keeps its last text and shows the reason |
| Other agents' MCP servers | read recent activity; read Figma frame text through tools0 | planning runs without that input and says so; the Figma source shows the reason |

## Business Rules
- No password, no Google login of its own, no break-glass login. Without an issuer configured the server refuses
  to start unless it is clearly on a developer machine.
- The tenant is the Zer0 tenant slug from the verified token and must be one this deployment serves. A person
  with no role on content0 in that tenant gets no session.
- Roles are read from the token at sign-in and on every MCP call: viewer reads; editor changes; admin approves,
  saves brand versions and manages connections. A role removed in Zer0 takes effect at the next sign-in or call.
- People are keyed by `sub` only, never matched by email. Tokens whose identity is not linked get no durable
  per-person data.
- MCP follows the standard: `POST /mcp`, bearer `CONTENT0_MCP_TOKEN` (unset = off), every call verified and run
  as that person; read tools marked read-only; write tools need editor or above (approval tools need admin);
  date filters `from` and `to` (exclusive); `limit` default 20, maximum 50; results carry `total` and
  `truncated`; every item with a page carries `url`; undeclared arguments are refused by name; a refused call is
  a tool result with `isError` and a plain reason.
- Tools:

  | Tool | Kind | Minimum role |
  |---|---|---|
  | `list_brands`, `get_brand` | read | viewer |
  | `list_posts` (status, channel, brand, `from`, `to`), `get_post` | read | viewer |
  | `list_review_queue` | read | viewer |
  | `get_calendar` (`from`, `to`), `list_ideas` | read | viewer |
  | `get_performance` (Phase 4) | read | viewer |
  | `add_idea` | write | editor |
  | `create_post` (topic, channels, format, direction) → starts production, returns the post's `url` | write | editor |
  | `refine_post`, `submit_for_review` | write | editor |
  | `get_post_pack` (Phase 3: the ready-to-post pack of an approved post, with a `url` per file) | read | viewer |
  | `schedule_post`, `mark_published` (live link) (Phase 4) | write | editor |
  | `approve_post`, `request_changes` | write | admin |

- Built in P3-C (`src/content0/mcp/tools.py`; the planned list above is the target, A165):

  | Tool | Kind | Minimum role | What it does |
  |---|---|---|---|
  | `list_brands` (`limit`) | read | viewer | id, name, saved version, ready to produce, `url` |
  | `create_post` (`topic`, `brand`, `channels` = `["linkedin"]`, `format` = `auto`, `creative_direction`) | write | editor | starts production like the create screen; returns `post_id`, `job_id`, status and the post's `url` |
  | `list_calendar` (`brand`, `from`, `to`, `limit`) | read | viewer | slots of this week and next by default (every brand): date, time, channel, status, topic, `url` (the post, else the calendar day) |
  | `propose_week` (`brand`, `week_start` = next Monday) | write | admin | starts the weekly batch proposal; returns batch id, job id and the plan's `url` |
  | `list_review_queue` (`brand`, `include_changes_requested`, `limit`) | read | viewer | posts in review, oldest first: title, brand, format, channels, brand checks summary, `url` |
  | `review_post` (`post_id`, `decision` = `approve` or `request_changes`, `comment`) | write | admin | the web review's rules: a failed check needs a written reason (A14); request changes needs a comment |
  | `get_ready_to_post_pack` (`post_id`) | read | viewer | per channel: caption, hashtags, files in order with absolute download links, notes |

  A brand is named by id or name; with one brand it may be left out. `brand` is optional everywhere.

- Borrowing is per use and short-lived: content0 stores no Google or Figma keys, and has no network keys to
  store because it calls no network. At sign-in it exchanges
  the ID token for a delegation and keeps it encrypted for later exchanges; background refresh asks Zer0 with the
  person who added the source as subject, and Zer0 decides.
- Zer0 is a convenience: with no connection, the same work is done by upload and paste, and the product says so
  in place. Posting does not depend on Zer0 at all: it is done from the ready-to-post pack, or by a publisher
  tool behind content0's own publisher interface (`publishing-performance.md`).
- Tokens are never logged. Sign-in, refusals and exchanges log the person's `sub`, the tenant and the decision.

> **Assumed (A42):** one deployment serves the tenants listed in `CONTENT0_ZER0_TENANTS` (`*` for any).

> **Assumed (A50):** in Phase 3 a Figma source yields the text of the chosen frames, read through tools0 where
> Figma lives today. Colours and text styles from Figma need Figma as a connection Zer0 lends (Phase 5).

> **Assumed (A51):** company activity is read from agents that offer a scope for it. Phase 3 builds and tests
> this against a stand-in agent; the real agent links are enabled with the cross-repo work in Phase 5.

> **Assumed (A60):** Zer0 lends no social-network connections. The cross-repo work in zer0 is only the content0
> registry entry and Figma as a lendable connection.

## Success Criteria
- [ ] Outside a developer machine, starting without `CONTENT0_ZER0_ISSUER` fails with a message naming the
      missing settings.
- [ ] The identity test matrix passes against a local stand-in issuer: valid token; wrong audience; wrong
      issuer; expired; bad signature; unknown key id (one refetch); tenant not served; missing role; viewer
      against editor and admin actions; missing header with identity required; state and nonce mismatch; PKCE;
      failed code exchange.
- [ ] Two people from two tenants signed in to the same deployment each see only their tenant's brands and
      posts.
- [ ] `tools/list` shows the tools above with read-only hints on the read tools; `list_posts` with `limit=60` is
      refused or capped at 50 with `truncated: true`; an unknown argument is refused by name; every post item has
      a `url` under `CONTENT0_PUBLIC_URL`.
- [ ] `create_post` as a viewer returns `isError` with "You don't have access…"; as an editor it starts a run and
      returns the post's `url`.
- [ ] A Google Doc source is read through a borrowed token from the stand-in issuer, and a refused exchange
      leaves the source in "Needs a Zer0 connection" with Zer0's sentence.
- [ ] A delegation is stored encrypted and is not present in any log line.
- [ ] `GET /health` returns `{"status": "ok", "version": "<commit>"}` and 503 with `"status": "error"` when the
      database is down.
- [ ] Every setting the code reads starts with `CONTENT0_`.
