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
