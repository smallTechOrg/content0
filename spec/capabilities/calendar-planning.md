# Capability: Calendar and weekly planning (Phase 2)

## What It Does
Gives each brand one calendar (themes, cadence, slots, a backlog of ideas, a status per item) that replaces the
team's spreadsheet, and proposes the coming week's posts for the content head to curate before anything is
produced.

## Inputs
| Input | Type | Source | Required |
|---|---|---|---|
| Themes | name, pillar, date range, notes | admin | no |
| Cadence rules | per brand: channel, weekday, time, format, optional pillar | admin | yes, to get slots |
| Ideas | text, optional link, priority, pinned or not | editors and admins; the agent (gaps, repurposing, company activity) | no |
| Time zone | per tenant | admin (first use takes the browser's) | yes |
| Strategy | pillars with target shares, offerings in priority order, goals | brand profile | automatic |
| Past posts | topics, pillars, openings, formats of the last 90 days | library | automatic |
| Property items | new items not yet repurposed | properties | automatic |
| Company activity | recent items from other Zer0 agents | Zer0, when connected | no |
| Curation | accept, swap, edit topic, add creative direction, skip, per slot | admin | yes, before production |

## Outputs
| Output | Type | Destination |
|---|---|---|
| Calendar | month and week views of slots with status: open, proposed, accepted, produced, in review, approved, scheduled, published, skipped | calendar screen |
| Backlog | ideas with source, priority, status (new, shortlisted, used, dismissed) | calendar side panel |
| Weekly batch proposal | per open slot: a topic, its pillar, why now, where it came from, a suggested format, and one alternative | curation view |
| Coverage | pillar × channel × format counts for 30 and 90 days against targets; the gaps | planning, properties screen |
| Produced posts | drafts linked to their slots | library, review queue |

## External Calls
| System | Operation | On Failure |
|---|---|---|
| LLM | propose topic candidates for the open slots; turn the largest gaps into idea suggestions | slots without a candidate stay open and say so; the rest of the proposal stands |
| Zer0 agents | recent company activity | planning runs without it and names what was not connected |
| Production | produce the accepted slots | per-post failures are shown on the slot; the others continue |

## Business Rules
- The calendar belongs to content0. No external sheet is read or written.
- Slots come from the cadence rules for a date range; a slot can also be added or removed by hand.
- The weekly batch covers the coming week (Monday to Sunday in the tenant's time zone). It can be run on demand
  at any time and runs by itself once a week.
- Pinned ideas are always proposed. Otherwise candidates are ranked by: closing a coverage gap, backlog
  priority, freshness of their source, and distance from what was posted in the last 30 days. No two posts in
  one week share a topic.
- Every proposed topic says where it came from (an idea, a property item, company activity, the brand's
  strategy) so the content head can judge it.
- Nothing is produced until the content head confirms. Curation is per slot: accept, take the alternative, pick
  any backlog idea, rewrite the topic, add creative direction, or skip.
- Accepted slots are produced in one run; each post lands as a draft linked to its slot, and the slot shows the
  post's status from then on.
- An idea used by a produced post is marked used and links to it. Dismissed ideas are not proposed again.
- Themes inform the proposal for dates inside their range; they do not force topics.
- Only admins change themes, cadence and the weekly batch. Editors add ideas.

> **Assumed (A49):** weeks start on Monday; the time zone is a tenant setting; the weekly run is scheduled for
> Friday 09:00 in that time zone and can be changed by the admin.

> **Assumed (A72):** slice P2-A's calendar rules. (1) Cadence slots are made only for dates from today (tenant
> zone) on: reading a past range shows what exists and makes nothing new. (2) One cadence rule per brand,
> channel, weekday and time (a second is 409 `conflict`), and one visible slot per brand, channel and instant: a
> slot added by hand at a taken moment is 409, and the cadence does not make a slot where a hand-made one
> already sits. (3) Themes may overlap; a slot's theme is the one in effect on its local date that started last,
> then the shorter one; creating, changing or deleting a theme re-themes the slots of the dates it covered.
> (4) "Untouched" open future slots (no topic, idea, post or batch) are what a changed rule re-makes and a
> deleted rule removes. (5) `PATCH` of a slot with `post_id` links that post of the same brand (one post fills
> one slot, 409 otherwise) and moves the slot to `produced`; the post's own `slot_id` is not changed (set at
> creation only, data.md). An idea put on a slot also gives its pillar when the slot has none. (6) In the
> backlog, an editor's `pinned`, `priority` or `status` equal to the stored value is not a change (no 403);
> an editor edits text, link, pillar and format only of ideas they created. Deleting an idea clears it from the
> slots that held it; they keep their topic.

## Success Criteria
- [ ] A cadence of two LinkedIn slots and seven X slots a week yields nine open slots for the coming week at the
      configured times in the tenant's time zone.
- [ ] With 40 past posts, 12 ideas (2 pinned) and 3 property items in the fixture, the proposal fills every open
      slot, includes both pinned ideas, repeats no topic, and each topic names its origin.
- [ ] The coverage matrix for the fixture equals the counts computed independently in the test.
- [ ] Swapping a slot for its alternative, editing another topic and adding direction to a third are reflected
      in the posts produced for those slots.
- [ ] Skipped slots produce nothing. A slot whose production failed shows the reason and a retry.
- [ ] A used idea links to its post and is not proposed in the next batch.
- [ ] With no activity provider connected, the proposal is produced and its summary says company activity was
      not connected.
- [ ] An editor can add an idea and cannot change the cadence (403).
- [ ] Calendar, backlog and batches of tenant `alpha` are invisible to tenant `beta`.
