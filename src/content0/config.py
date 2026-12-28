"""Typed ``CONTENT0_*`` settings. Declared once here, including the settings of later phases."""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from content0.errors import ConfigError

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE: Path | None = REPO_ROOT / ".env"  # tests set this to None so they never read the developer's .env
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"
OLD_DATABASE_FILE = REPO_ROOT / "data" / "content0.db"  # the old app's database: never opened (A32)
DEFAULT_DATABASE_FILE = REPO_ROOT / "data" / "local" / "content0.sqlite3"
DEFAULT_FILES_DIR = REPO_ROOT / "data" / "local" / "files"

ENVS = ("local", "test", "staging", "production")
LOG_FORMATS = ("console", "json")
JOB_MODES = ("thread", "inline", "cloud_tasks")
FILES_BACKENDS = ("local", "gcs")
BROWSER_CHANNELS = ("chrome", "chromium")

_ENUM_FIELDS = (
    "env", "log_format", "log_level", "job_mode", "files_backend", "browser_channel", "publisher",
    "performance_source",
)


def _strip_comment(value: Any) -> Any:
    """`thread  # the default` -> `thread` (enum-like values tolerate inline comments)."""
    if isinstance(value, str):
        return value.split("#", 1)[0].strip()
    return value


def sqlite_file(database_url: str) -> Path | None:
    """The file behind a SQLite URL, or None for other engines and in-memory databases."""
    if not database_url.startswith("sqlite"):
        return None
    _, _, rest = database_url.partition(":///")
    if not rest or rest == ":memory:":
        return None
    path = Path(rest.split("?", 1)[0])
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CONTENT0_", extra="ignore", env_ignore_empty=True, env_file_encoding="utf-8",
    )

    env: str = "local"
    host: str = "127.0.0.1"
    port: int = 8010
    public_url: str = "http://127.0.0.1:8010"
    version: str = "dev"
    log_format: str | None = None
    log_level: str = "INFO"

    database_url: str = f"sqlite:///{DEFAULT_DATABASE_FILE}"
    test_database_url: str | None = None
    auto_migrate: bool = True
    db_pool_size: int = 2
    db_max_overflow: int = 1

    files_backend: str = "local"
    files_dir: Path = DEFAULT_FILES_DIR
    files_bucket: str | None = None

    default_tenant: str = "local"

    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_model: str | None = None
    llm_model_fast: str | None = None
    llm_max_tokens: int = 8000
    llm_timeout_s: float = 240
    llm_max_retries: int = 3
    llm_parallel: int = 3

    job_mode: str = "thread"
    job_workers: int = 2

    browser_channel: str = "chrome"
    render_timeout_s: float = 30
    ffmpeg_path: Path | None = None
    video_fps: int = 30
    video_max_seconds: int = 20
    gif_width: int = 540
    gif_fps: int = 15
    motion_fix_attempts: int = 2
    design_fix_rounds: int = 1

    max_upload_mb: int = 20
    fetch_max_pages: int = 8

    zer0_issuer: str | None = None
    zer0_client_id: str = "content0"
    zer0_client_secret: SecretStr | None = None
    zer0_tenants: str | None = None
    mcp_token: SecretStr | None = None
    require_identity: bool = True
    secret_key: SecretStr | None = None
    session_hours: int = 12
    session_recheck_minutes: int = 10
    cookie_secure: bool = False
    internal_token: SecretStr | None = None
    tick_service_account: str | None = None   # A238: Cloud Scheduler calls /internal/tick as this Google account
    cloud_tasks_queue: str | None = None
    agent_urls: str | None = None

    publisher: str = "zernio"            # A223: the posting service; "none" turns it off; "linkedin" is dormant (A221)
    performance_source: str = "zernio"
    linkedin_version: str = "202511"     # LinkedIn-Version header of the REST API (YYYYMM)
    linkedin_api_base: str = "https://api.linkedin.com"
    # A222: posting services. A deployment-wide key (secret store) is the fallback when a tenant has not pasted its
    # own key on Connections; tests point the base at a fake. Ayrshare is the documented fallback: key only, no
    # provider built yet.
    zernio_api_key: SecretStr | None = None
    zernio_api_base: str = "https://zernio.com/api/v1"
    zernio_webhook_secret: SecretStr | None = None
    ayrshare_api_key: SecretStr | None = None

    # A232: a Figma personal access token for a single-tenant deployment or local testing; a token pasted on
    # Connections or a connection lent by Zer0 wins. Tests point the base at a fake.
    figma_token: SecretStr | None = None
    figma_api_base: str = "https://api.figma.com/v1"
    # A233: making posts with AI (Create, weekly plan, video). Off for now: the screens are hidden, nothing is removed.
    create_enabled: bool = False

    @field_validator(*_ENUM_FIELDS, mode="before")
    @classmethod
    def _enum_like(cls, value: Any) -> Any:
        return _strip_comment(value)

    @field_validator("default_tenant", mode="before")
    @classmethod
    def _tenant_slug(cls, value: Any) -> Any:
        return _strip_comment(value)

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        from content0.tenancy.context import is_tenant_slug

        _require_one_of("CONTENT0_ENV", self.env, ENVS)
        _require_one_of("CONTENT0_JOB_MODE", self.job_mode, JOB_MODES)
        _require_one_of("CONTENT0_FILES_BACKEND", self.files_backend, FILES_BACKENDS)
        _require_one_of("CONTENT0_BROWSER_CHANNEL", self.browser_channel, BROWSER_CHANNELS)
        if self.log_format is not None:
            _require_one_of("CONTENT0_LOG_FORMAT", self.log_format, LOG_FORMATS)
        if not is_tenant_slug(self.default_tenant):
            raise ValueError("CONTENT0_DEFAULT_TENANT must be a tenant slug: lower-case letters, digits and "
                             "hyphens, 2 to 31 characters")
        if sqlite_file(self.database_url) == OLD_DATABASE_FILE.resolve():
            raise ValueError("CONTENT0_DATABASE_URL points at data/content0.db, the old app's database. "
                             "It is never opened; use another file (the default is data/local/content0.sqlite3)")
        if self.llm_base_url:
            self.llm_base_url = self.llm_base_url.rstrip("/")
        return self

    # --- derived values -------------------------------------------------------------------------

    @property
    def resolved_log_format(self) -> str:
        return self.log_format or ("console" if self.env == "local" else "json")

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_api_key and self.llm_api_key.get_secret_value()
                    and self.llm_model)

    @property
    def llm_fast_model(self) -> str | None:
        return self.llm_model_fast or self.llm_model

    @property
    def llm_models(self) -> list[str]:
        """Every distinct configured model slug (main first)."""
        models = [m for m in (self.llm_model, self.llm_model_fast) if m]
        return list(dict.fromkeys(models))

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def host_is_loopback(self) -> bool:
        if self.host == "localhost":
            return True
        try:
            return ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            return False

    @property
    def developer_mode(self) -> bool:
        """No login, one tenant: only on a developer machine (A41)."""
        return self.env in ("local", "test") and not self.zer0_issuer and self.host_is_loopback

    @property
    def served_tenants(self) -> list[str]:
        """Zer0 tenant slugs this deployment serves; ``["*"]`` means any (A42)."""
        if not self.zer0_tenants:
            return [self.default_tenant]
        return [t.strip() for t in self.zer0_tenants.split(",") if t.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def agent_url_map(self) -> dict[str, str]:
        """``tools0=https://…/mcp;sales0=https://…/mcp`` -> {"tools0": "https://…/mcp", …} (Phase 3)."""
        pairs = (item.split("=", 1) for item in (self.agent_urls or "").split(";") if "=" in item)
        return {name.strip(): url.strip() for name, url in pairs}

    def agent_token(self, name: str) -> str | None:
        """``CONTENT0_AGENT_TOKEN_<NAME>``: content0's bearer token on that agent's MCP server (Phase 3)."""
        key = f"CONTENT0_AGENT_TOKEN_{name.upper().replace('-', '_')}"
        value = os.environ.get(key)
        if not value and ENV_FILE is not None and ENV_FILE.is_file():
            value = dotenv_values(ENV_FILE).get(key)
        return value or None


def _require_one_of(variable: str, value: str, allowed: tuple[str, ...]) -> None:
    if value not in allowed:
        raise ValueError(f"{variable} must be one of: {', '.join(allowed)}")


def check_startup(settings: Settings) -> None:
    """Start-up rules that refuse to serve. Messages name variables and never echo a value."""
    if settings.env not in ("local", "test"):
        missing = [
            name for name, value in (
                ("CONTENT0_ZER0_ISSUER", settings.zer0_issuer),
                ("CONTENT0_ZER0_CLIENT_SECRET", settings.zer0_client_secret),
                ("CONTENT0_SECRET_KEY", settings.secret_key),
            ) if not value
        ]
        if missing:
            raise ConfigError(f"CONTENT0_ENV is not local or test, so these must be set: {', '.join(missing)}")
    if settings.env == "local" and settings.zer0_issuer:
        missing = [name for name, value in (("CONTENT0_ZER0_CLIENT_SECRET", settings.zer0_client_secret),
                                            ("CONTENT0_SECRET_KEY", settings.secret_key)) if not value]
        if missing:   # sign-in cookies must never be sealed with the developer-mode key
            raise ConfigError(f"CONTENT0_ZER0_ISSUER is set, so these must be set too: {', '.join(missing)}")
    if settings.env == "local" and not settings.zer0_issuer and not settings.host_is_loopback:
        raise ConfigError("CONTENT0_HOST is not a loopback address and CONTENT0_ZER0_ISSUER is not set. "
                          "Developer mode (no login) is only for a developer machine: bind to 127.0.0.1 "
                          "or configure Zer0 sign-in")
    _check_runtime(settings)


def _check_runtime(settings: Settings) -> None:
    """The production runtime's settings belong together (A184)."""
    if settings.files_backend == "gcs" and not (settings.files_bucket or "").strip():
        raise ConfigError("CONTENT0_FILES_BACKEND=gcs needs CONTENT0_FILES_BUCKET")
    if settings.job_mode == "cloud_tasks":
        missing = [name for name, value in (("CONTENT0_CLOUD_TASKS_QUEUE", settings.cloud_tasks_queue),
                                            ("CONTENT0_INTERNAL_TOKEN", settings.internal_token)) if not value]
        if missing:
            raise ConfigError(f"CONTENT0_JOB_MODE=cloud_tasks needs these: {', '.join(missing)}")
        if not settings.public_url.startswith("https://") and settings.env not in ("local", "test"):
            raise ConfigError("CONTENT0_JOB_MODE=cloud_tasks needs an https CONTENT0_PUBLIC_URL (Cloud Tasks calls it)")
    if settings.env == "production":
        if settings.is_sqlite:
            raise ConfigError("CONTENT0_ENV=production needs a Postgres CONTENT0_DATABASE_URL")
        if settings.job_mode == "inline":
            raise ConfigError("CONTENT0_ENV=production cannot use CONTENT0_JOB_MODE=inline")
        if not settings.public_url.startswith("https://"):
            raise ConfigError("CONTENT0_ENV=production needs an https CONTENT0_PUBLIC_URL")
        if not settings.cookie_secure:
            raise ConfigError("CONTENT0_ENV=production needs CONTENT0_COOKIE_SECURE=true")


_settings: Settings | None = None


def load_settings() -> Settings:
    """Read the environment (and ``.env`` when ``ENV_FILE`` is set). Raises ``ConfigError`` on bad values."""
    try:
        return Settings(_env_file=ENV_FILE)  # type: ignore[call-arg]
    except ValueError as exc:  # pydantic ValidationError is a ValueError
        problems = []
        for error in getattr(exc, "errors", lambda: [])():
            location = ".".join(str(part) for part in error.get("loc", ()))
            variable = f"CONTENT0_{location.upper()}" if location else ""
            message = str(error.get("msg", "")).removeprefix("Value error, ")
            problems.append(message if message.startswith("CONTENT0_") or not variable
                            else f"{variable}: {message}")
        raise ConfigError("; ".join(problems) or "Invalid settings") from None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def reset_settings(settings: Settings | None = None) -> None:
    """Forget the cached settings (tests), or install the given ones."""
    global _settings
    _settings = settings
