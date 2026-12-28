# Capability: Publishing and performance (pack: Phase 1; scheduling, published status, performance: Phase 4)

## What It Does
Gives every approved post a ready-to-post pack (caption, hashtags, files, one-click copy, download), takes
approved posts to "scheduled" and "published" with the live link, and records how each published post
performed. content0 integrates with no network's API of its own: the posting service Zernio, behind one
interface, posts the same pack to the LinkedIn company page, X and Instagram and reads the page's posts and
numbers; with no service connected, a person posts from the pack.

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| Approved post | captions and the selected visual per channel | review workflow | yes |
| Channel account (Phase 4) | per brand and channel: handle, page address, and how it is posted (by hand, or through the publisher) | admin | no; without one the channel is posted by hand |
| Schedule (Phase 4) | date and time per channel, or "now"; or the post's calendar slot | editor or admin | to schedule |
| Mark as published (Phase 4) | the live link, and the time | the person who posted | when posted by hand |
| Publisher result (Phase 4) | published with the live link, or failed with a reason | the connected publisher | when posted through the publisher |
| Numbers (Phase 4) | impressions, reactions, comments, shares, clicks, follows | typed in, a CSV import, or the connected performance source | no |

## Outputs
| Output | Type | Destination |
|---|---|---|
| Ready-to-post pack (Phase 1) | per chosen channel: the caption exactly as approved, its hashtags, the image, slides, PDF or video in that channel's size, notes on the channel's limits; one-click copy of caption and of hashtags; download of each file, of one channel, or of everything as one archive | post page; the person posting; the publisher |
| Publication per channel (Phase 4) | scheduled time, status (scheduled, ready to post, publishing, published, failed, cancelled), live link | post page, calendar |
| Post status (Phase 4) | scheduled when every chosen channel has a time; published when every chosen channel is published | library, calendar |
| Performance (Phase 4) | numbers per publication over time, each with its origin; totals per post, channel, pillar, format and visual type; best and weakest posts | performance screen, planning |
| Publisher and performance-source state (Phase 4) | connected, or not connected with what to do | connections screen, post page |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| Publisher (one interface; none connected in this product today) | hand over one channel's pack with a key that identifies the publication; receive "published" with the live link, or "failed" with a reason | with no publisher connected nothing is called and the publication becomes "ready to post"; a temporary failure is retried up to 3 times with growing waits and the same key; then "failed" with the reason and two actions: retry, or post by hand from the pack |
| Performance source (one interface; none connected today) | ask for the numbers of published posts by their live links | nothing is called when not connected; a failure leaves the existing numbers untouched and shows the reason |
| Scheduler | wake up every minute for due publications and once a day for numbers | missed ticks are caught up at the next one; anything more than 24 hours late waits for a person to confirm |

There is no call to LinkedIn, X, Instagram or any other network, and no token is borrowed from Zer0 for one.

## Business Rules
- The pack exists only for an approved post (later also scheduled and published). It is assembled when asked
  for, from the approved captions and the selected visual, and is never stored. Changing an approved post
  returns it to draft, withdraws the pack and cancels its pending publications, with a notice.
- The caption in the pack is the approved text, unchanged. Hashtags are read from it by code, in order, each
  once.
- Each channel gets the visual in the size made for it. A carousel for LinkedIn also carries the PDF, to be
  posted as a document; Instagram takes the slides as a multi-image post; X takes up to four images.
- The channel's limits are stated as notes on the pack (caption length, number of images, number of hashtags).
  In Phase 4 a post that cannot fit a channel is reported before scheduling, not at posting time.
- Only approved posts can be scheduled.
- "No publisher connected" is a normal state, shown with what it means ("Post from the ready-to-post pack and
  mark the post as published."). It is the state until a Zernio key is set, and the pack stays the fallback when a hand-off fails.
- There is exactly one publisher interface and exactly one performance interface, for every channel. The core
  never knows which tool is behind them. The pack is what the publisher receives.
- A due publication is handed to the publisher only when one is connected and the channel's account says
  "through the publisher". In every other case it becomes "ready to post" for a person. An admin can move any
  single publication to "by hand" at any time.
- A post is never published twice: one hand-off per publication, each carrying the same key on every retry.
- "Mark as published" needs the live link (an http or https address) and records who marked it and when.
- Numbers are kept as snapshots over time with their origin (typed, imported, performance source). A number
  nobody supplied stays empty. Totals never depend on the origin.
- Performance feeds planning as short "what works" notes the content head can read and switch off.
- Reading and downloading the pack: any role. Scheduling, marking as published and entering numbers: editor.
  Channel accounts and posting modes: admin.

> **Assumed (A52):** no per-network API integration is built for publishing or performance (owner decision,
> 2026-12-20). One `Publisher` and one `PerformanceSource` interface each have a "none" implementation and a
> stand-in in the test tree. Since A222 (SMA-253) the real implementation of both is the posting service
> Zernio (one OAuth connection per page; text, images, PDF document carousels, video; schedule, edit, delete;
> webhooks; reads every page post with its numbers). Ayrshare is the fallback provider behind the same
> interfaces (`CONTENT0_AYRSHARE_API_KEY` is a placeholder). scraper0 (SMA-187) is not the posting or reading
> route; its `recent_activity` is at most an optional extra reader.

> **Assumed (A53):** the tracked numbers are impressions, reactions, comments, shares, clicks and follows. They
> are typed in or imported by CSV, and supplied by Zernio through the same interface.

> **Assumed (A58):** the pack exists from Phase 1 for approved posts only, is built on request and never
> stored; hashtags are read from the caption by code.

> **Assumed (A59):** "mark as published" with the live link stays in Phase 4, which owns the scheduled and
> published statuses and the per-channel publication record. In Phase 1 the pack shows it as a labelled stub.

> **Assumed (A61):** hand-off to a connected publisher happens only for channels set to "through the
> publisher"; everything else is "ready to post". A failed hand-off can be retried or switched to the pack.

## Success Criteria

Phase 1 (the pack):

- [ ] The pack of an approved image post for LinkedIn and X lists two channels, each with the exact approved
      caption and the PNG of that channel's size; the bytes of each file equal the stored rendition.
- [ ] A caption "Ship faster. #DevTools #AI #devtools" yields the hashtags `#DevTools`, `#AI`.
- [ ] The pack of an approved carousel has every slide in order for each channel, the PDF for LinkedIn only,
      and for X with more than four slides a note saying X takes four images.
- [ ] The pack of an approved video has the MP4 and the GIF for each channel.
- [ ] The archive of the whole pack contains, per channel folder, `caption.txt` equal to the caption,
      `hashtags.txt` when there are hashtags, and every listed file with identical bytes; with a channel given
      it contains only that folder; with a channel the post does not have the answer is 422.
- [ ] The pack of a draft or in-review post is refused (409) with "Approve this post to get its ready-to-post
      pack."; editing an approved post's caption makes the pack refuse again until it is re-approved.
- [ ] A viewer can read and download the pack.
- [ ] The pack and archive of a post of tenant `alpha` answer 404 for tenant `beta`.
- [ ] In the web app, "Copy caption" puts exactly the caption on the clipboard and "Copy hashtags" the
      hashtags separated by spaces.

Phase 4:

- [ ] With no publisher connected, scheduling an approved post ends, at the scheduled time, in "ready to post";
      the stand-in publisher's record shows it was never called.
- [ ] Marking it published with a link sets the publication to published with that link, the person and the
      time; when all chosen channels are published the post is published. A link that is not http or https is
      refused (422).
- [ ] With the stand-in publisher connected and the channel set to "through the publisher", a due publication
      is handed over once: the stand-in received that channel's pack with the exact caption and file ids, and
      the publication stores the returned link.
- [ ] A stand-in that answers with a temporary failure twice and then succeeds received the same key three
      times and the publication is published once.
- [ ] A stand-in that keeps failing yields status "failed" with the reason; "post by hand instead" moves it to
      "ready to post".
- [ ] With the stand-in connected but the channel set to "by hand", the stand-in is not called.
- [ ] Scheduling a draft is refused (409). Editing an approved, scheduled post cancels the publication.
- [ ] A ten-slide carousel for X is reported before scheduling as exceeding four images, with the choice to
      post the first four or split it by hand.
- [ ] Typed-in numbers and a CSV import appear in the post's performance with their origin; a malformed CSV
      row is reported with its line number and the rest are imported; the totals per pillar equal the sums
      computed in the test from a fixture of at least 40 publications.
- [ ] With the stand-in performance source connected, a refresh stores its readings with origin "source"; with
      none connected the refresh action is absent and the daily tick calls nothing.
- [ ] A viewer cannot schedule or mark as published (403); an editor cannot change a channel account (403).
- [ ] Accounts, publications and numbers of tenant `alpha` are invisible to tenant `beta`.
- [ ] No module under `src/` imports or names a network API host: a test scans the source tree for
      `api.linkedin.com`, `api.twitter.com`, `api.x.com`, `graph.facebook.com` and `graph.instagram.com` and
      fails on any hit.
