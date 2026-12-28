# Zernio (formerly Late): what content0 uses, and how

Zernio is the posting service content0 uses to post to and read LinkedIn company pages, X and Instagram (owner
decision A222, 2026-12-24). This file records what the API really does, as read from the official sources on
2026-12-24 and confirmed with **read-only** calls against the owner's live account (accounts, health, page posts,
analytics). Nothing was created, scheduled, edited or deleted live. "Not confirmed" marks where the docs are silent.

Sources:
- [OAv1] https://zernio.com/openapi.json (v1, info.version `1.20261224.131152`, 1067 paths). Authoritative for v1.
- [OAv2] https://zernio.com/openapi-v2.json (v2).
- [IDX] https://docs.zernio.com/llms.txt and https://docs.zernio.com/llms-full.txt
- [MIG] https://docs.zernio.com/resources/migrations/migrating-from-v1.md
- [WH] https://docs.zernio.com/webhooks.md
- [RL] https://docs.zernio.com/guides/rate-limits.md
- [PR] https://docs.zernio.com/pricing/social.md
- [LIVE] read-only calls on 2026-12-24 with the owner's key (ids and tokens redacted below).

## Which API version content0 uses

content0 uses **v1** (`https://zernio.com/api/v1`, setting `CONTENT0_ZERNIO_API_BASE`).

- Zernio recommends v2 (`https://api.zernio.com/v2`) for new integrations. v1 gets bug and security fixes until
  2027-03-07 and keeps working after that, without updates [MIG].
- content0 chose v1 because its shapes are confirmed against the live account, and v1 is the version where the
  page's own posts arrive with their numbers in one call (`GET /v1/analytics?accountId=`).
- Every Zernio call goes through one module, `src/content0/providers/posting/zernio.py`. Moving to v2 means
  changing that module and its fake only. Open item O1.

## Auth and limits

- Every request sends `Authorization: Bearer <API key>` [OAv1 securitySchemes.bearerAuth] [LIVE].
- A bad key answers 401 with `code` `invalid_credentials`. A missing key answers 401 with `missing_credentials`.
- Error envelope (v1, flat) [LIVE]:
  `{"error": "...", "type": "not_found", "code": "endpoint_not_found", "docUrl": "...", "details": {...}}`.
  `type` is one of `invalid_request_error`, `authentication_error`, `permission_error`, `not_found`,
  `rate_limit_error`, `platform_error` or `api_error`.
- Rate limit: 60 requests a minute for 0-2 connected accounts, 600 for 3-1,000 [RL]. Every answer carries
  `x-ratelimit-limit`, `x-ratelimit-remaining` and `x-ratelimit-reset` (unix seconds) [LIVE]. A 429 carries
  `Retry-After`. content0 treats 429 and 5xx as retryable.
- Per account, Zernio caps posting at 25 posts an hour and 50 a day on LinkedIn (more on X and Instagram).
  Posts over the cap are held, not refused [OAv1 readme].
- Pricing: the first 2 connected accounts are free. Accounts 3-10 cost $6 each a month, 11-100 $3, then $1.
  Posts are unlimited and profiles are free. A card is needed before the 3rd account; without one, Zernio answers
  402 `PAYMENT_REQUIRED` with `reason: free_tier_exceeded` [PR]. Posts to X are paid from a prepaid balance:
  $0.015 a post, $0.20 with a link [OAv1 POST /v1/posts].

## Profiles and accounts

- A **profile** groups connected accounts. content0 uses the key's default profile unless the connection names
  one (`profile_id`). `GET /v1/profiles` answers `{profiles: [{_id, name, isDefault, timezone, accountCount, ...}]}`
  [LIVE].
- `GET /v1/accounts` answers `{accounts: [...], hasAnalyticsAccess}` [LIVE]. The fields content0 reads:

| Field | Meaning | content0 |
|---|---|---|
| `_id` | the Zernio account id | `channel_account.external_account_id` |
| `platform` | `linkedin`, `twitter`, `instagram`, ... | channel (`twitter` is X) |
| `username`, `displayName` | handle or page name | shown, and kept as the handle |
| `profileUrl` | `https://www.linkedin.com/company/<vanity>/` for a page | `channel_account.page_url` |
| `metadata.accountType` | `personal` or `organization` (LinkedIn) [LIVE] | only `organization` can be picked for a LinkedIn company page |
| `metadata.organizationInfo` | `{id, urn: "urn:li:organization:<n>", name, logoUrl, vanityName}` [LIVE] | URN kept, sent as `organizationUrn` |
| `isActive`, `enabled` | the account can be used | |
| `needsReconnection` | the login expired or was revoked | state "needs reconnecting" |
| `platformStatus` | `active` or `restricted` | state "error" when restricted |
| `followersCount` | | shown |

  The docs do not list `metadata.accountType`, but the live answer carries it on both LinkedIn accounts (open item
  O2). When it is missing, content0 falls back to `metadata.organizationInfo` being present.
- Health: `GET /v1/accounts/health` answers `{summary: {total, healthy, warning, error, needsReconnect},
  accounts: [{accountId, platform, username, status: healthy|warning|error, canPost, canFetchAnalytics,
  needsReconnect, tokenValid, tokenExpiresAt, issues[]}]}` [LIVE]. `GET /v1/accounts/{id}/health` adds
  `tokenStatus` and `permissions` [LIVE]. content0 uses the list to set the account states.

### Connecting an account

`GET /v1/connect/{platform}?profileId=<id>&redirect_url=<absolute url>` answers `{authUrl, state}` [OAv1].
- content0 sends the admin to `authUrl` in a new tab.
- For LinkedIn, Zernio's hosted screen asks whether to connect the member's personal profile or a page they
  administer. Each choice becomes its own account. The live account shows both kinds after one login [LIVE].
- The redirect adds `connected=<platform>&profileId&accountId&username` on success, and `error=...` (with
  `error_message`) on failure. content0 does not depend on the redirect: on return, "Refresh accounts" re-reads
  `GET /v1/accounts`.
- To reconnect an expired account, send `reconnectAccountId=<id>` on the same call. It keeps the account id and
  its history.
- `platform` values content0 uses: `linkedin`, `twitter`, `instagram`.
- Zernio also has a headless mode (`headless=true`, `GET /v1/connect/pending-data`,
  `POST /v1/connect/linkedin/select-organization`). content0 does not use it.

## Media

`POST /v1/media/presign` with `{filename, contentType, size}` answers
`{uploadUrl, publicUrl, key, expiresIn: 3600}` [OAv1].
- content0 PUTs the file's bytes to `uploadUrl` with the same `Content-Type`, then uses `publicUrl` in
  `mediaItems[].url`.
- `contentType` includes `image/png`, `image/jpeg`, `image/gif`, `video/mp4` and `application/pdf`.
- Media must be a public HTTPS URL, so content0's own files, which need sign-in, are always presigned first.
- LinkedIn takes up to 20 images, or 1 video, or 1 PDF (100 MB and 300 pages at most). Types cannot be mixed
  [OAv1 LinkedInPlatformData].

## Creating a post

`POST /v1/posts`, JSON body [OAv1]:

| Field | content0 sends |
|---|---|
| `content` | the pack's caption for that channel, unchanged (hashtags included: Zernio does not append `hashtags`) |
| `mediaItems[]` | `{type: image\|video\|gif\|document, url: <publicUrl>, title?}` in the pack's posting order |
| `platforms[]` | one entry: `{platform, accountId, platformSpecificData?}` |
| `scheduledFor` | ISO 8601 with `Z` (scheduling), omitted with `publishNow` |
| `publishNow` | `true` for "Publish now" |
| `timezone` | omitted (every time is sent in UTC) |
| `externalId` | the publication's idempotency key (`pub_...:<attempt>`), filterable with `GET /v1/posts?externalId=` |
| `metadata` | `{content0_tenant, content0_publication}`, echoed back in webhooks |
| `title` | the post's title (stored only) |

Per platform (`platformSpecificData`):
- LinkedIn: `organizationUrn` (the page), `documentTitle` (required for a PDF carousel). Also available but
  not used: `firstComment`, `disableLinkPreview`, `poll`, `reshareUrl`.
- X (`twitter`): content0 sends up to 4 images. Also available: `threadItems`, `poll`.
- Instagram: a carousel is a multi-image post; one video becomes a Reel. Also available:
  `contentType: story`, `firstComment`.

### Idempotency (the "never twice" rule)

From the POST /v1/posts description [OAv1]:
- `Idempotency-Key` header, up to 255 characters, 24-hour window. A retry with the same key returns **200** with
  the original post (`message: "Post already exists (idempotent retry)"`) and creates nothing. The match is on the
  key alone, not the body.
- While the first request is still being processed, a retry gets **409** `code: idempotency_conflict` with
  `Retry-After`.
- If the first request failed without creating a post, a retry with the key is processed as new.
- Separately, the same content to the same account within 24 hours answers 409 `duplicate_content`
  (with `existingPostId` in `details`).

content0 sends the publication's key both as `Idempotency-Key` and as `externalId`. Before any retry after a
timeout or an unclear answer, it lists `GET /v1/posts?externalId=<key>` and adopts the post it finds. The
externalId check still works after the 24-hour window.

### Answers

- `201 {message, post, warnings?}`: created.
- `200`: an idempotent retry. `post` is the original.
- `207`: created, but the inline publish (`publishNow`, or a `scheduledFor` already past) did not fully succeed.
  Each platform's outcome is in `post.platforms[]`.
- `202`: X is waiting for balance.
- `400` validation. `403 ACCOUNT_DISCONNECTED` (reconnect). `404 account_not_found` (the account id is stale).
  `409 duplicate_content` or `idempotency_conflict`. `422 account_restricted`. `429`. `503` (a timed-out write may
  have completed: check before resubmitting).

A `scheduledFor` in the past is not refused: the post is published at once, like `publishNow`.

## The post object

- `post.status` is one of `draft`, `pending_approval`, `scheduled`, `publishing`, `published`, `partial`,
  `failed` or `cancelled` [OAv1 Post].
- `post.platforms[]` carries `{platform, accountId, status, platformPostId, platformPostUrl, publishedAt,
  errorMessage, errorCategory, errorSource, platformError, removedFromPlatformAt}`.
  - The platform `status` is one of `pending`, `processing`, `uploading`, `published`, `failed` or `cancelled`.
  - `errorCategory` is one of `auth_expired`, `user_content`, `user_abuse`, `account_issue`,
    `platform_rejected`, `platform_error`, `platform_rate_limit`, `quota_exhausted`, `system_error` or `unknown`.
- `platformPostUrl` is the live link, for example `https://www.linkedin.com/feed/update/urn:li:share:<n>` [LIVE].

content0 maps them as follows:

| Zernio | content0 publication |
|---|---|
| post accepted with `scheduledFor` | `scheduled`, handed over (`service_state = accepted`) |
| `publishing` | `publishing` |
| platform `published` with `platformPostUrl` | `published`, with the URL and `platformPostId` as `external_id` |
| platform `failed` | `failed`, with `errorMessage` and a code from `errorCategory`; `auth_expired` also marks the account "needs reconnecting" |
| `cancelled`, or 404 on read | `cancelled` |

## Reading, changing and cancelling posts

- `GET /v1/posts/{postId}` answers `{post}`.
- `GET /v1/posts` answers `{posts, pagination: {page, limit, total, pages, nextCursor}}` [LIVE]. Filters content0
  uses: `externalId`, `status`, `accountId`, `fromDate`, `toDate`, `limit`, `page`. An unknown query parameter
  answers 400, which names it.
- `PUT /v1/posts/{postId}` changes a draft, scheduled, failed, partial or cancelled post. content0 uses it to
  reschedule with `{scheduledFor}`. A published post can only change `externalId` and recycling; its text is
  edited with `POST /v1/posts/{postId}/edit` `{platform, content, accountId?}`, which content0 does not use.
- `DELETE /v1/posts/{postId}` deletes any post that is not `published`, and is how a scheduled post is cancelled.
  Before a new version of a post is sent, content0 deletes the old one, found by its id or, after a lost answer, by its
  `externalId`; when Zernio refuses because it has gone out, content0 marks it as published (A237).
  Zernio checks for due posts every minute, so delete at least a minute before `scheduledFor`. It answers 400
  `invalid_resource_state` for a published post. content0 does not take posts down from the platform.
- `POST /v1/posts/{postId}/unpublish` `{platform, accountId?}` removes a published post from the platform (not on
  Instagram). content0 does not use it.
- `POST /v1/posts/{postId}/retry` retries the failed platforms of a failed or partial post. content0 does not use
  it: a retry in content0 goes through the same idempotent hand-off.

## Reading the page's own posts, and numbers

`GET /v1/analytics?accountId=<id>&fromDate=YYYY-MM-DD&limit=50&page=N` [LIVE]:
- It returns **every** post on a LinkedIn company page, including the ones not made through Zernio
  (`isExternal: true`, `latePostId: null`).
- Each post has `{_id, latePostId, content, publishedAt, status, platformPostUrl, mediaType: text|image|carousel|video,
  thumbnailUrl, mediaItems[], analytics{...}, platforms[{platform, platformPostId, accountId, platformPostUrl,
  analytics, syncStatus}]}`.
- `analytics` holds `impressions, reach, likes, comments, shares, saves, clicks, views, follows, reposts,
  engagementRate, lastUpdated` [LIVE]. Platform-specific fields (Instagram Reels and so on) are ignored.
- The response also has `overview: {totalPosts, publishedPosts, scheduledPosts, lastSync}`,
  `pagination: {page, limit, total, pages}` and `accounts[]`.
- `fromDate` defaults to 90 days ago; the range is 366 days at most. content0 asks for the last 365 days.
  Keep paging until `page == pages`: a page can be short.
- A single-post lookup with `postId` may answer 202 (still syncing) or 424 (failed everywhere).
- **`publishedAt` of a LinkedIn page post is its creation time, not when it went live** [LIVE, 2026-12-28]: for a post
  scheduled in LinkedIn's own scheduler it is the moment it was scheduled. `GET /v1/accounts/{id}/posts`
  (`createdTime`) is the same. No Zernio field carries the live time; see A231 for how content0 gets it.
- `GET /v1/analytics` listed 45 of the page's 64 posts of the last 365 days: none before February 2026, and three
  later ones missing [LIVE, 2026-12-28]. Why is not known.
- LinkedIn **personal** profiles have no listing: their external posts are not discovered [OAv1 GET /v1/analytics].
  content0 reads company pages only.
- Zernio syncs each account about every 90 minutes and caches analytics for 60 minutes.

content0 maps Zernio's numbers as `impressions`, `likes` (reactions), `comments`, `shares`, `clicks`, `saves` and
`follows`.

Posts scheduled outside content0 (A230): `GET /v1/posts?status=scheduled&accountId=<id>&limit=50&page=N` lists every
post still waiting to go out on the account, including ones scheduled in Zernio's own screens. content0 leaves out a
post whose id is on one of its publications or whose `externalId` is one of its keys (`pub_...`), keeps the rest in
`external_post` (text, `scheduledFor`) and shows them read-only on the Calendar. The list is read with the page's
posts ("Read from Zernio" and the daily tick).

Posts deleted on the page (A236): `GET /v1/accounts/{id}/posts?limit=100` reads the page live from the platform, without
numbers: `{status, pagination: {hasMore, nextCursor}, lastUpdated, posts: [{id, message, createdTime, permalink, ...}]}`
[LIVE 2026-12-28: 45 posts, and a post deleted on LinkedIn that day was not in it, while the analytics list still had
it]. "Read from Zernio" compares it with content0's own published posts.

Also available, not used: `POST /v1/posts/sync-external {accountId, url?}` (fetch a post just published by hand now, instead of waiting for
the 90-minute sync); `GET /v1/analytics/delta` together with the `analytics.synced` webhook.

## Webhooks

- Register with `POST /v1/webhooks/settings` `{name, url, secret, events[], isActive}`. `GET` lists them as
  `{webhooks: []}` [LIVE]. There are 50 endpoints per user [WH].
- v1 never generates a secret: content0 generates one per connection and sends it.
- Every delivery carries `X-Zernio-Event`, `X-Zernio-Event-Id` (the dedupe key, the same on every retry) and
  `X-Zernio-Signature`. The legacy `X-Late-*` copies are still sent.
- The signature is the **lowercase hex HMAC-SHA256 of the raw body**, keyed with the secret [WH].
  content0 compares it in constant time.
- Events content0 subscribes to: `post.published`, `post.failed`, `post.partial`, `post.cancelled`,
  `post.platform.published`, `post.platform.failed`, `account.disconnected`.
- Payload: `{id, event, timestamp, post: {id, status, scheduledFor, publishedAt, platforms: [{platform, status,
  accountId, platformPostId, publishedUrl, error, errorCategory}], metadata}}`. In webhooks the link is named
  `publishedUrl`, not `platformPostUrl`.
  `account.disconnected` carries `account: {accountId, platform, username, disconnectionType, reason}`.
- Delivery: the endpoint must answer 2xx within 5 seconds. There are up to 7 attempts over about 51 hours
  (408, 429, 5xx and timeouts are retried), and delivery is at least once.

content0's endpoint is `POST /hooks/zernio/{connection_id}`. It needs no sign-in, verifies the signature with
that connection's secret, ignores an event id it has already seen, and then updates the publication. Polling
`GET /v1/posts/{id}` on the tick is the fallback when webhooks are not registered (no public URL) or are lost.

## How content0 maps onto Zernio (summary)

| content0 | Zernio |
|---|---|
| Connect Zernio (paste key) | `GET /v1/accounts` to check the key; key stored encrypted per tenant (optionally per brand) |
| Connect LinkedIn page / X / Instagram | `GET /v1/connect/{platform}` → `authUrl` |
| Pick the account per brand and channel | `GET /v1/accounts` and `GET /v1/accounts/health` |
| Publish now | presign + PUT each file → `POST /v1/posts` with `publishNow: true` and `Idempotency-Key` |
| Schedule | the same with `scheduledFor` (Zernio posts it at the time, even if content0 is down) |
| Reschedule | `PUT /v1/posts/{id}` `{scheduledFor}` |
| Cancel | `DELETE /v1/posts/{id}` |
| Status and live link | webhook `post.*`; fallback `GET /v1/posts/{id}` on the tick |
| Before a retry | `GET /v1/posts?externalId=<key>` |
| Page posts into Properties ("already said") | `GET /v1/analytics?accountId=` (all pages, last 365 days) |
| Numbers | the same call, matched to publications by live link or Zernio post id |

## Not confirmed (open items)

- O1. v1 vs v2. content0 is on v1. Moving to v2 means a new client module (cursor lists, the `{error: {...}}`
  envelope, `platformOptions`, a required `Idempotency-Key`, 202 jobs, Standard Webhooks signatures). Do it
  before 2027-03-07 to keep getting fixes.
- O2. `metadata.accountType` is present on the live accounts but not documented.
- O3. The webhook signature encoding (lowercase hex of the raw body) is documented but not yet seen live:
  content0 has no public URL yet. The live check does not register a webhook.
- O4. How many posts Zernio syncs back for a LinkedIn page is not documented. The live page returned all 33.
- O5. Instagram and X have not been connected yet, so their account and analytics shapes are from the docs only.
- O6. A `scheduledFor` less than a minute ahead can publish before a cancel arrives (Zernio's one-minute check).
  content0 refuses to cancel within 2 minutes of the time and says so.

## The live check (`scripts/zernio_live_check.py`)

Run it once, by hand, after the account exists and the page is connected. It is never run by tests or CI.

```
uv run python scripts/zernio_live_check.py --list                           # read-only: accounts and their ids
uv run python scripts/zernio_live_check.py --i-understand --account <smallTech page account id>
```

- It reads the key from `CONTENT0_ZERNIO_API_KEY` (through content0's settings; never printed).
- It refuses to run without `--i-understand` and an explicit `--account`, and refuses an account that is not a
  LinkedIn `organization` (a personal profile), unless `--allow-non-linkedin` is given for an X or Instagram
  account.
- With `--account`, it:
  1. lists the accounts;
  2. schedules ONE post with the text "content0 test, will be deleted", at least 24 hours ahead (default 48),
     with its own `Idempotency-Key` and `externalId`;
  3. reads it back by id and by `externalId`;
  4. deletes it, and checks that reading it again answers 404;
  5. lists the page's posts (`GET /v1/analytics?accountId=`) and prints the numbers of one.
- The post never publishes: it is deleted about a day before its time. If the script stops after step 2, it
  prints the post id and the `DELETE` to run.
- It prints a pass or fail line per step, with ids redacted except the test post's own id.
