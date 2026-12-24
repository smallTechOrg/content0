"""The Zernio live check (SMA-253): run once, by hand, against the real account. Never run by tests or CI.

    uv run python scripts/zernio_live_check.py --list
    uv run python scripts/zernio_live_check.py --i-understand --account <the smallTech page account id>

``--list`` is read-only: it prints the connected accounts (kind, name, id) so you can pick the page's id.

With ``--i-understand --account <id>`` it:
  1. lists the accounts and checks that <id> is a LinkedIn company page (``organization``), never a personal profile
     (``--allow-non-linkedin`` lets an X or Instagram account through instead);
  2. schedules ONE post, text "content0 test, will be deleted", at least 24 hours ahead (``--hours``, default 48),
     with its own Idempotency-Key and externalId;
  3. reads it back by id and by externalId, and checks the idempotent retry returns the same post;
  4. deletes it and checks that reading it again finds nothing;
  5. lists the page's posts (``GET /v1/analytics?accountId=``) and prints the numbers of one.

The key comes from ``CONTENT0_ZERNIO_API_KEY`` through content0's settings and is never printed. The post is
deleted about a day before its time, so it never publishes; if the script stops after step 2 it prints the post id
and the call to delete it by hand.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import sys
import uuid

from content0.config import get_settings
from content0.providers.posting.base import ServiceError, ServicePostRequest
from content0.providers.posting.zernio import ZernioService

TEST_TEXT = "content0 test, will be deleted"
MIN_HOURS = 24


def _short(value: str | None) -> str:
    return f"…{value[-4:]}" if value else "-"


def _step(ok: bool, text: str) -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {text}")
    return ok


async def _list(service: ZernioService) -> list:
    accounts = await service.list_accounts()
    print(f"{len(accounts)} connected account(s):")
    for account in accounts:
        print(f"  {account.platform:<10} {account.kind:<13} {account.state:<16} {account.name!r:<32} id={account.id}")
    return accounts


async def _check(service: ZernioService, account_id: str, hours: int, allow_other: bool) -> int:
    accounts = await service.list_accounts()
    account = next((item for item in accounts if item.id == account_id), None)
    if not _step(account is not None, f"account {_short(account_id)} is connected"):
        return 2
    assert account is not None
    if account.platform == "linkedin":
        if not _step(account.kind == "organization", f"{account.name!r} is a LinkedIn company page, not a personal "
                                                     "profile"):
            return 2
    elif not allow_other:
        _step(False, f"{account.name!r} is a {account.platform} account; pass --allow-non-linkedin to use it")
        return 2
    if account.channel is None:
        _step(False, f"content0 does not post to {account.platform}")
        return 2

    key = f"content0-live-check-{uuid.uuid4()}"
    at = dt.datetime.now(dt.UTC).replace(microsecond=0) + dt.timedelta(hours=hours)
    request = ServicePostRequest(channel=account.channel, account_id=account.id, caption=TEST_TEXT, media=[],
                                 key=key, scheduled_for=at, account_urn=account.urn, title=TEST_TEXT,
                                 metadata={"content0_live_check": "1"})
    created = await service.create_post(request)
    print(f"      test post id={created.id} scheduled for {at.isoformat()}")
    print(f"      if this script stops now, delete it: curl -X DELETE -H 'Authorization: Bearer $KEY' "
          f"{service.base}/posts/{created.id}")
    failures = 0
    try:
        failures += not _step(created.status == "scheduled", f"created as scheduled (status {created.status})")
        again = await service.create_post(request)
        failures += not _step(again.id == created.id, "the same Idempotency-Key returns the same post")
        by_id = await service.get_post(created.id)
        failures += not _step(by_id is not None and by_id.key == key, "read back by id, externalId matches")
        by_key = await service.find_by_key(key)
        failures += not _step(by_key is not None and by_key.id == created.id, "found by externalId (reconcile)")
    finally:
        await service.delete_post(created.id)
        gone = await service.get_post(created.id)
        failures += not _step(gone is None, "deleted; reading it again finds nothing")

    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=365)
    page = await service.page_posts(account.id, since)
    failures += not _step(len(page) > 0, f"{len(page)} post(s) on the page in the last 365 days")
    external = [post for post in page if post.service_post_id is None]
    print(f"      {len(external)} of them made outside Zernio")
    if page:
        sample = page[0]
        print(f"      newest: {sample.published_at} {sample.media_type} {sample.url}")
        print(f"      numbers: {sample.numbers.as_dict()}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="read-only: list the connected accounts")
    parser.add_argument("--account", help="the Zernio account id to test (the LinkedIn company page)")
    parser.add_argument("--i-understand", action="store_true",
                        help="schedule and delete one real test post on that account")
    parser.add_argument("--hours", type=int, default=48, help="how far ahead the test post is scheduled (>= 24)")
    parser.add_argument("--allow-non-linkedin", action="store_true", help="allow an X or Instagram account")
    args = parser.parse_args()

    settings = get_settings()
    key = settings.zernio_api_key.get_secret_value().strip() if settings.zernio_api_key else ""
    if not key:
        print("CONTENT0_ZERNIO_API_KEY is not set (put it in the secret store or .env).", file=sys.stderr)
        return 2
    service = ZernioService(key, settings.zernio_api_base)
    try:
        if args.list:
            asyncio.run(_list(service))
            return 0
        if not args.i_understand or not args.account:
            print("Refusing: this schedules and deletes a real post. Pass --i-understand and --account <id> "
                  "(see --list).", file=sys.stderr)
            return 2
        if args.hours < MIN_HOURS:
            print(f"Refusing: schedule at least {MIN_HOURS} hours ahead.", file=sys.stderr)
            return 2
        return asyncio.run(_check(service, args.account, args.hours, args.allow_non_linkedin))
    except ServiceError as exc:
        print(f"[FAIL] Zernio: {exc.code}: {exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
