"""Shared fixtures: env isolation, a throwaway database, tenant contexts, the fake LLM, an API client.

What is set for every test (never the developer's real data):
  CONTENT0_ENV=test, CONTENT0_JOB_MODE=inline, CONTENT0_DATABASE_URL -> a fresh SQLite file in a temporary
  directory (or CONTENT0_TEST_DATABASE_URL when set, in a schema of its own), CONTENT0_FILES_DIR -> a
  temporary directory. Tests that are not marked ``live`` never read ``.env``. Every table is emptied after
  each test. ``data/content0.db`` (the old app's database) must be byte-for-byte untouched by a full run.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from content0 import config
from content0.config import Settings, get_settings, reset_settings
from content0.db.base import Base
from content0.db.engine import get_engine, reset_engine
from content0.deps import Deps, build_deps, reset_deps
from content0.jobs import runner
from content0.tenancy.context import Actor, Role, TenantContext
from tests.fakes.fake_llm import FakeLLM

REPO_ROOT = Path(__file__).resolve().parents[1]
OLD_DB = REPO_ROOT / "data" / "content0.db"
REAL_ENV_FILE = REPO_ROOT / ".env"
TEST_SCHEMA = "content0_test"
_KEEP_ENV = {"CONTENT0_TEST_DATABASE_URL"}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--require-postgres", action="store_true", default=False,
                     help="fail unless CONTENT0_TEST_DATABASE_URL points at a Postgres server (A30)")


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("--require-postgres", default=False):
        url = os.environ.get("CONTENT0_TEST_DATABASE_URL", "")
        if not url.startswith("postgresql"):
            raise pytest.UsageError("--require-postgres: set CONTENT0_TEST_DATABASE_URL to a Postgres URL "
                                    "(postgresql+psycopg://user:password@host:5432/database)")


def _old_db_state() -> tuple[int, int] | None:
    if not OLD_DB.exists():
        return None
    stat = OLD_DB.stat()
    return stat.st_size, stat.st_mtime_ns


def _postgres_schema(url: str, create: bool) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE"))
        if create:
            connection.execute(text(f"CREATE SCHEMA {TEST_SCHEMA}"))
    engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _test_environment() -> Iterator[Path]:
    """Point every setting at throwaway places, migrate, and prove the old database was not touched."""
    before = _old_db_state()
    workdir = Path(tempfile.mkdtemp(prefix="content0-tests-"))
    saved = {key: value for key, value in os.environ.items() if key.startswith("CONTENT0_")}
    for key in saved:
        if key not in _KEEP_ENV:
            del os.environ[key]

    test_url = os.environ.get("CONTENT0_TEST_DATABASE_URL")
    if test_url:
        _postgres_schema(test_url, create=True)
        separator = "&" if "?" in test_url else "?"
        database_url = f"{test_url}{separator}options=-csearch_path%3D{TEST_SCHEMA}"
    else:
        database_url = f"sqlite:///{workdir / 'test.sqlite3'}"
    os.environ.update({
        "CONTENT0_ENV": "test",
        "CONTENT0_JOB_MODE": "inline",
        "CONTENT0_DATABASE_URL": database_url,
        "CONTENT0_FILES_DIR": str(workdir / "files"),
        "CONTENT0_LOG_LEVEL": "WARNING",
    })
    config.ENV_FILE = None
    reset_settings()
    reset_engine()
    reset_deps()

    from content0.db.revision import upgrade_to_head

    upgrade_to_head()
    try:
        yield workdir
    finally:
        runner.reset_job_pool()
        reset_deps()
        reset_engine()
        reset_settings()
        if test_url:
            _postgres_schema(test_url, create=False)
        for key in [key for key in os.environ if key.startswith("CONTENT0_")]:
            del os.environ[key]
        os.environ.update(saved)
        config.ENV_FILE = REAL_ENV_FILE
        shutil.rmtree(workdir, ignore_errors=True)
        assert _old_db_state() == before, "data/content0.db was modified by the test run (A32)"


@pytest.fixture(autouse=True)
def _isolation(request: pytest.FixtureRequest, _test_environment: Path) -> Iterator[None]:
    """Fresh settings and wiring per test; ``.env`` is read only by tests marked ``live``; every table is
    emptied afterwards."""
    live = request.node.get_closest_marker("live") is not None
    config.ENV_FILE = REAL_ENV_FILE if live else None
    reset_settings()
    reset_deps()
    try:
        yield
    finally:
        runner.reset_job_pool()
        config.ENV_FILE = None
        reset_settings()
        reset_deps()
        with get_engine().begin() as connection:
            for table in reversed(Base.metadata.sorted_tables):
                connection.execute(table.delete())
        reset_engine()   # also forgets which tenant rows exist


@pytest.fixture
def settings() -> Settings:
    return get_settings()


@pytest.fixture
def workdir(_test_environment: Path) -> Path:
    """The run's temporary directory (database and file store live here)."""
    return _test_environment


@pytest.fixture
def make_ctx() -> Callable[..., TenantContext]:
    """``make_ctx("alpha", role="editor", sub="u1")`` -> a TenantContext."""

    def _make(tenant: str = "local", role: Role = "admin", sub: str | None = None) -> TenantContext:
        sub = sub or f"{tenant}-{role}"
        return TenantContext(tenant=tenant, actor=Actor(sub=sub, email=f"{sub}@example.test", name=sub.title()),
                             role=role, source="web")

    return _make


@pytest.fixture
def alpha(make_ctx: Callable[..., TenantContext]) -> TenantContext:
    """Admin of tenant ``alpha``."""
    return make_ctx("alpha")


@pytest.fixture
def beta(make_ctx: Callable[..., TenantContext]) -> TenantContext:
    """Admin of tenant ``beta``."""
    return make_ctx("beta")


@pytest.fixture
def ctx(make_ctx: Callable[..., TenantContext]) -> TenantContext:
    """Admin of the developer-mode tenant (``local``)."""
    return make_ctx("local")


@pytest.fixture
def deps(fake_llm: FakeLLM) -> Deps:
    """The process wiring with the fake LLM installed (real database, real local file store)."""
    from content0.deps import get_deps

    return get_deps()


@pytest.fixture
def fake_llm() -> FakeLLM:
    """A ``FakeLLM`` installed as ``deps.llm`` through ``reset_deps``. Script it with ``fake_llm.replies``."""
    fake = FakeLLM()
    wiring = build_deps()
    wiring.llm = fake
    reset_deps(wiring)
    return fake


@pytest.fixture
def app():  # type: ignore[no-untyped-def]
    from content0.api.app import create_app

    return create_app()


@pytest.fixture
def client(app) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    """The API in developer mode: tenant ``local``, actor ``dev``, role ``admin``."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client_as(app) -> Iterator[Callable[[TenantContext], TestClient]]:  # type: ignore[no-untyped-def]
    """``client_as(alpha)`` -> a client whose requests run with that context (``get_ctx`` overridden;
    tests only). Calling it again switches the context of the same app."""
    from content0.tenancy.deps import get_ctx

    opened: list[TestClient] = []

    def _as(context: TenantContext) -> TestClient:
        app.dependency_overrides[get_ctx] = lambda: context
        if not opened:
            test_client = TestClient(app)
            test_client.__enter__()
            opened.append(test_client)
        return opened[0]

    try:
        yield _as
    finally:
        for test_client in opened:
            test_client.__exit__(None, None, None)
        app.dependency_overrides.clear()
