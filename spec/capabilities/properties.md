# Capability: Properties (Phase 2; performance per property in Phase 4)

## What It Does
Keeps a tab on the tenant's own properties (website, blog, social accounts): knows what was already said,
turns long content into post and carousel candidates, tracks how each property performs, and points out gaps
in coverage.

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| Property | kind (website, blog, LinkedIn page, X account, Instagram account), address, name | admin | yes |
| Website and blog content | pages found through the sitemap, the RSS feed, or links given by hand | read by content0 | automatic after adding |
| Social post history | pasted posts or a CSV export (date, text, link); from Phase 4 also the posts published through content0, with their live links | person / content0's own publications | no |
| Repurpose request | one item, optional creative direction | editor | no |
| Strategy targets | pillars with shares, cadence | brand profile, calendar | automatic |

## Outputs
| Output | Type | Destination |
|---|---|---|
| Items | per property: title, date, link, text, topics, and the posts already made from it | properties screen; search used by production and planning |
| "Already said" context | passages of earlier content on the same subject | every plan, so a new post builds on or avoids it |
| Repurpose candidates | per long item: points with their supporting passage quoted, each with a suggested format | picker; picked ones become ideas or posts |
| Coverage and gaps | counts by pillar, channel, format and period; suggested ideas for the largest gaps | properties screen, backlog |
| Performance per property (Phase 4) | totals and trends from published posts | performance screen |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| Web pages, sitemap, RSS | read the tenant's own site and blog | the property shows when it was last read and why the read failed; earlier items stay |
| LLM | split a long item into candidates; describe the largest gaps as ideas | the item stays available for a retry; coverage counts do not depend on the model |

No network is read: content0 has no integration with any network's API.

## Business Rules
- Properties are per brand. Reading them is on demand and once a day.
- Items are indexed in the brand's knowledge search, marked as the brand's own published content, so plans can
  cite them and avoid repeating them.
- A candidate must carry a passage quoted from the item. Posts made from an item use that item as their fact
  source and link back to it.
- A sequence of points suggests a carousel; a single figure suggests an image; video only on request.
- Repurposing never copies long passages into a caption: it restates in the brand voice with the item as source.
- Coverage is counted by code from posts and items. Gap suggestions go to the backlog as ideas from the agent
  and wait for the content head; they are never produced by themselves.
- An item that was repurposed shows the posts made from it and is not offered again by the weekly batch unless
  the content head asks.
- Social history is what people paste or import, plus (from Phase 4) what was published through content0. That
  is the normal state, not a gap to be filled by a connection.
- Performance per property (Phase 4) is the sum of the numbers recorded for the publications on that property's
  channel (`publishing-performance.md`).

> **Assumed (A47):** website and blog content comes from the sitemap, RSS or given links (static pages, at most
> 200 items per property), and social history from pasted text or CSV. content0 never reads from a network's
> API.

> **Assumed (A90):** a "failed draft" (left out of coverage, A67) is a `draft` whose last production job
> (`post.job_id`) failed and that has no visual (`asset`) at all; a failed draft that kept a visual still counts.

> **Assumed (A91):** coverage details. A post counts once per channel it is made for. Pillar names match the
> profile's case-insensitively. A cadence rule with a pillar puts all its slots on that pillar; the others are split
> by `share` (pillars without a share split the rest evenly; shares above 1 in total, or a rest nobody takes, are
> scaled to 1); with no pillars the targets sit on the `null` row, which never yields a gap. Targets are fractional,
> rounded to 2 decimals. `cells` hold every key with a count or a target; `pillars` lists the profile's pillars,
> then any other pillar seen, by name. Ties between gaps: 30-day window first, then pillar, channel, format order.

> **Assumed (A92):** reading. A blog tries its feed first (the given `feed_url`, the address itself when it is a
> feed, or the feed the page announces), then `/sitemap.xml`; a website the other way round. A sitemap index is
> followed for at most 5 child sitemaps; only same-site pages are read; at most 200 per read, newest `lastmod`
> first. A sitemap page already stored is not fetched again unless its `lastmod` is newer. A feed entry shorter
> than 1,000 characters is read from its page once (when that page is new). XML with a DTD is refused. A failed
> read fails the job with the reason, keeps every item and `last_good_read_at`; a property left `reading` with no
> running job shows `failed` ("The last read stopped before it finished."). Beyond 200 items, the oldest items
> without posts are removed.

> **Assumed (A93):** history import. A CSV row needs a date (`YYYY-MM-DD` or an ISO date and time), a text, a
> web address or nothing as `link`, and `image`, `carousel`, `video` or nothing as `format`; more fields than
> the header is malformed. In a paste the date is optional. A dated post is stored at 12:00 in the tenant's zone.
> The title is the first line (at most 120 characters); topics are the most frequent search terms. The 2,000-item
> cap is reported per line. A post with no format is listed but not counted in coverage (A67).

> **Assumed (A94):** repurposing checks (code). A passage is accepted when it matches the item up to whitespace and
> is stored as the item's own text (20 to 1,200 characters); a candidate whose point or slides hold a number the
> item does not is dropped; at most 5 per window and 20 per run, repeated passages dropped. The format is decided
> by code: 3 or more slide points make a carousel, a video only when asked for and suggested, otherwise an image.
> A run replaces the item's `new` candidates only when it kept at least one; when every window's call fails the
> job fails and nothing changes. `candidate_count` leaves out dismissed candidates.

> **Assumed (A95):** `item_facts` gives at most 20 passages (about 18,000 characters, the opening of a long
> item); `already_said` gives at most one passage per item.

> **Assumed (A96):** gap ideas: one per distinct (pillar, channel, format), largest first, at most `max_ideas`,
> with no `source_ref`. The largest gap always gets an idea: when the model leaves it out, code adds a plain one
> ("A carousel post for X on Culture") with the counts as its reason.

> **Assumed (A97):** picking. Into a post: the topic is the candidate's point; for a carousel the slides, in order,
> are added to the direction's notes and `slide_count` is their number (3-10) unless the person set it. Into an
> idea: the text is the point, the reason quotes the passage, the link is the item's address. A dismissed
> candidate can still be picked; a picked one cannot be picked again or dismissed (409).

> **Assumed (A98):** a property's default name is the host without `www.` (site, blog) or the last part of the
> address (social account). A social account is `ready` from the start; a website or blog is `reading` from the
> moment its read is submitted.

## Success Criteria
- [ ] Adding a blog by its feed address lists its items with titles, dates and links.
- [ ] A plan for a topic the blog already covered includes that item among its context, and the post page shows
      it under "already said".
- [ ] Repurposing a 2,000-word fixture article yields at least three candidates, each with a passage that occurs
      verbatim in the article.
- [ ] Picking a candidate with a sequence of five points and format carousel produces a carousel whose slides
      contain no number absent from the article.
- [ ] The item then shows the post made from it.
- [ ] Importing a CSV of 25 past posts lists 25 items; a malformed row is reported with its line number and the
      rest are imported.
- [ ] The coverage matrix for a fixture brand equals the independently computed counts, and the largest gap
      appears among the suggested ideas.
- [ ] An unreachable site leaves earlier items in place and shows the reason and the time of the last good read.
- [ ] Properties and items of tenant `alpha` are invisible to tenant `beta`, including through search.
