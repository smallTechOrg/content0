"""``content0`` command: serve | migrate | check-llm | gen-secret-key."""

from __future__ import annotations

import argparse
import sys

from content0.config import check_startup, get_settings
from content0.errors import ConfigError


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from content0.api.app import create_app
    from content0.db import revision
    from content0.logging import configure_logging, get_logger

    settings = get_settings()
    configure_logging(settings.resolved_log_format, settings.log_level)
    check_startup(settings)
    log = get_logger("content0.cli")
    if not revision.is_at_head():
        if not settings.auto_migrate:
            raise ConfigError("The database is not at the latest migration and CONTENT0_AUTO_MIGRATE is off. "
                              "Run `uv run content0 migrate`")
        revision.upgrade_to_head()
        log.info("database_migrated", revision=revision.current_revision())
    app = create_app(settings)
    uvicorn.run(app, host=args.host or settings.host, port=args.port or settings.port, log_config=None,
                access_log=False)
    return 0


def _migrate(_args: argparse.Namespace) -> int:
    from content0.db import revision

    get_settings()
    revision.upgrade_to_head()
    print(f"Database at revision {revision.current_revision()} (head {revision.head_revision()})")
    return 0


def _check_llm(_args: argparse.Namespace) -> int:
    from content0.llm.check import main as check_main

    return check_main()


def _gen_secret_key(_args: argparse.Namespace) -> int:
    from cryptography.fernet import Fernet

    print(Fernet.generate_key().decode("ascii"))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="content0", description="content0: content operations agent")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the API and the web app (http://127.0.0.1:8010/)")
    serve.add_argument("--host", default=None, help="bind address (default CONTENT0_HOST)")
    serve.add_argument("--port", type=int, default=None, help="port (default CONTENT0_PORT)")
    serve.set_defaults(run=_serve)
    commands.add_parser("migrate", help="apply database migrations").set_defaults(run=_migrate)
    commands.add_parser("check-llm", help="one minimal real call per configured model").set_defaults(run=_check_llm)
    commands.add_parser("gen-secret-key", help="print a new CONTENT0_SECRET_KEY").set_defaults(run=_gen_secret_key)
    args = parser.parse_args(argv)
    try:
        return int(args.run(args) or 0)
    except ConfigError as exc:
        print(f"content0 cannot start: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
