# Capability: Review workflow

## What It Does
Takes a post from draft through review to final approval by the content head, with edits, refinement by
instruction, creative-direction overrides, comments and a full history, so that what is approved is exactly what
will be published.

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| Caption edit | text per channel | editor | no |
| Visual edit | on-image text and data, visual type, mode, size per channel | editor | no |
| Refine instruction | free text, or a quick choice (shorter, punchier, add proof, add a call to action, less salesy, tell it as a story); target: all captions, one caption, or the visual | editor | no |
| Option choice | which image option to use | editor | no |
| Status action | submit for review, back to draft, request changes (Phase 2), approve | editor / admin | yes to move on |
| Override reason | text, 10-500 characters | admin | only to approve with a failed check |
| Comment (Phase 2) | text, anchored to the post, a caption or a slide | viewer and above | no |
| Restore | a revision number | editor | no |

## Outputs
| Output | Type | Destination |
|---|---|---|
| Updated post | captions, visual, check results | post page |
| Revision | number, what happened, who, when, a snapshot of captions and visual content | history |
| Status | draft, in review, approved (Phase 2 adds changes requested; Phase 4 adds scheduled and published) | post page, library, queue |
| Review queue (Phase 2) | posts in review with their check summary | content head |
| Notifications (Phase 2) | "submitted for review", "changes requested", "approved", "commented" | in-app; through Zer0 in Slack from Phase 3 |
| Audit trail | status changes, approvals, overrides | stored per post |
| Ready-to-post pack | available once the post is approved (`publishing-performance.md`) | post page |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| LLM | rewrite captions or the on-image content following an instruction | the post is left exactly as it was; the reason is shown with a retry |
| Headless browser, ffmpeg | re-render after a visual edit, refine or restore | the visual is marked failed with the reason; the previous files remain in the earlier revision |

## Business Rules
- Roles: editors create, edit, refine, re-render and submit; only admins approve, request changes and override.
  Viewers read and, from Phase 2, comment. One person may hold every role.
- Phase 1 statuses and moves: draft → in review (editor); in review → draft (editor); in review → approved
  (admin); approved → draft (editor, and automatically on any content change).
- A post can be submitted only when no run is in progress and it has a selected visual that rendered.
- Approval requires every slide of the selected visual to pass its checks, or a written reason from the admin,
  which is stored and shown.
- Any change to the content of an approved post returns it to draft: an approval refers to exactly one content.
  The ready-to-post pack is offered only while the post is approved, so what is copied and downloaded is
  exactly what was approved.
- Manual edits never call the model. A visual edit that is structurally invalid is refused. One that breaks a
  brand rule is the person's call: the broken rule is shown before saving, and after saving the render is
  checked and flagged like any other.
- Refining keeps the brand voice, the platform rules and the facts rule: nothing new is claimed that the brand's
  sources, the topic or the references do not support.
- Overrides of layout (visual type), mode, size and angle are part of the post's creative direction and are kept
  across re-renders.
- Every production, edit, refine, re-render, restore and status change adds a revision. Any revision can be
  viewed and restored; a restore is itself a new revision. Up to 50 revisions are kept per post; the first is
  always kept.
- While the agent is working on a post, other changes to that post are refused with a clear message.
- Phase 2: "request changes" needs a comment; comments can be resolved; posts whose checks all pass can be
  approved in bulk; every status change notifies the people involved.

> **Assumed (A13):** editing an approved post returns it to draft.

> **Assumed (A48):** notifications are in-app only in Phase 2; Slack messages arrive with the Zer0 wiring.

> **Assumed (A56):** role capabilities are as in `architecture.md` › Roles; the content head is the admin.

> **Assumed (A80):** a post's `allowed_transitions` lists `changes_requested` for an admin while it is in review
> (and `archived` for an admin from any other status); the UI reaches `changes_requested` only through
> "request changes" with its comment, and `POST /api/posts/{id}/status` with it answers 409.

> **Assumed (A81):** the status changes that notify are submit and resubmit (`submitted`), request changes
> (`changes_requested`, the comment as body) and approve (`approved`, the override reason as body when there is
> one). Back to draft, archive and restore notify nobody: there is no notification kind for them.

> **Assumed (A82):** a slide anchor's `slide_index` must be below the asset's number of slides or scenes (422
> otherwise). Comments can be written in any status, archived included, and while a job runs: they do not
> change the post.

> **Assumed (A83):** a reply to a reply joins the thread of its first comment (one level of threads); a reply
> must be on the same post. `include_resolved=false` hides resolved comments and the replies of a resolved
> thread. Resolving and reopening notify nobody.

> **Assumed (A84):** the queue's `submitted_at` is the post's last move into `in_review` in the audit trail (a
> post without one sorts by its creation); `author_name` is the author's name in `app_user`, else the `sub`.
> Bulk approve handles each id once, each post in its own transaction; the skip reasons are "This post is not
> in review.", "The agent is still working on this post.", a failed check (an unrendered visual counts as one)
> and "not found" for an unknown id or one of another tenant.

> **Assumed (A85):** the `system` actor of scheduled work is nobody to notify: a post made by the weekly run
> has no author to tell about changes requested or an approval.

## Success Criteria
- [ ] Editing a caption saves the text, recomputes its limit flags and adds a revision "edit".
- [ ] Refining one caption with "shorter" yields a shorter text for that channel only, a revision "refine", and
      the previous text viewable in history.
- [ ] Changing the mode of a visual re-renders it in that mode, re-runs the checks and adds a revision.
- [ ] Editing on-image text to 40 words for a brand with a 35-word limit shows the broken rule before saving;
      saving renders it, the check `max_words` fails, and the visual is flagged. A structurally invalid edit (an
      unknown visual type, eleven slides) is refused with the reason and nothing is rendered.
- [ ] Restoring revision 1 brings back its captions and visual content as a new revision.
- [ ] A viewer cannot edit (403). An editor cannot approve (403). An admin can.
- [ ] Draft → approved directly is refused (409). In review → approved works for an admin.
- [ ] Approving a flagged post without a reason is refused; with a reason it succeeds and the reason is shown.
- [ ] Editing an approved post sets it back to draft and records it in the audit trail.
- [ ] While a run is in progress, an edit request answers 409 with "The agent is still working on this post."
- [ ] Phase 2: requesting changes without a comment is refused; the author sees a notification; the queue shows
      only posts in review for the caller's tenant.
