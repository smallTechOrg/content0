from __future__ import annotations

import pytest

from content0 import config
from content0.config import OLD_DATABASE_FILE, REPO_ROOT, Settings, check_startup, load_settings
from content0.errors import ConfigError


def make(**overrides) -> Settings:  # type: ignore[no-untyped-def]
    return Settings(_env_file=None, **overrides)


def test_defaults_are_the_documented_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CONTENT0_ENV", "CONTENT0_JOB_MODE", "CONTENT0_DATABASE_URL", "CONTENT0_FILES_DIR",
                 "CONTENT0_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    settings = make()
    assert (settings.env, settings.host, settings.port) == ("local", "127.0.0.1", 8010)
    assert settings.public_url == "http://127.0.0.1:8010"
    assert settings.version == "dev"
    assert settings.database_url == f"sqlite:///{REPO_ROOT / 'data' / 'local' / 'content0.sqlite3'}"
    assert settings.files_dir == REPO_ROOT / "data" / "local" / "files"
    assert settings.default_tenant == "local"
    assert (settings.job_mode, settings.job_workers) == ("thread", 2)
    assert (settings.llm_max_tokens, settings.llm_timeout_s, settings.llm_max_retries, settings.llm_parallel) == (
        8000, 240, 3, 3)
    assert (settings.publisher, settings.performance_source) == ("zernio", "zernio")   # A223 (LinkedIn API dormant)
    assert settings.zernio_api_base == "https://zernio.com/api/v1" and settings.zernio_api_key is None
    assert settings.ayrshare_api_key is None
    assert settings.browser_channel == "chrome"
    assert settings.resolved_log_format == "console"
    assert settings.developer_mode is True
    assert settings.llm_configured is False


def test_log_format_defaults_to_json_outside_local() -> None:
    assert make(env="test").resolved_log_format == "json"
    assert make(env="test", log_format="console").resolved_log_format == "console"


def test_llm_settings_keep_working_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTENT0_LLM_BASE_URL", "https://gateway.example.test/v1/")
    monkeypatch.setenv("CONTENT0_LLM_API_KEY", "sk-not-a-real-key")
    monkeypatch.setenv("CONTENT0_LLM_MODEL", "some/model")
    settings = make()
    assert settings.llm_configured is True
    assert settings.llm_base_url == "https://gateway.example.test/v1"
    assert settings.llm_fast_model == "some/model"
    assert settings.llm_models == ["some/model"]


def test_the_api_key_is_never_printable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTENT0_LLM_API_KEY", "sk-not-a-real-key")
    settings = make()
    assert "sk-not-a-real-key" not in repr(settings)
    assert "sk-not-a-real-key" not in str(settings.model_dump())


def test_empty_values_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTENT0_LLM_MODEL", "")
    monkeypatch.setenv("CONTENT0_PORT", "")
    settings = make()
    assert settings.llm_model is None
    assert settings.port == 8010


def test_enum_like_values_tolerate_inline_comments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTENT0_JOB_MODE", "inline   # for tests")
    monkeypatch.setenv("CONTENT0_PUBLISHER", " none # nothing connected")
    settings = make()
    assert settings.job_mode == "inline"
    assert settings.publisher == "none"


@pytest.mark.parametrize(("variable", "value"), [
    ("CONTENT0_ENV", "qa-box"), ("CONTENT0_JOB_MODE", "celery"), ("CONTENT0_BROWSER_CHANNEL", "firefox"),
    ("CONTENT0_FILES_BACKEND", "s3"), ("CONTENT0_DEFAULT_TENANT", "Not A Slug"),
])
def test_an_invalid_value_is_refused_naming_the_variable_and_not_the_value(
        monkeypatch: pytest.MonkeyPatch, variable: str, value: str) -> None:
    monkeypatch.setenv(variable, value)
    monkeypatch.setattr(config, "ENV_FILE", None)
    with pytest.raises(ConfigError) as error:
        load_settings()
    assert variable in str(error.value)
    assert value not in str(error.value)


def test_the_old_database_path_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTENT0_DATABASE_URL", f"sqlite:///{OLD_DATABASE_FILE}")
    monkeypatch.setattr(config, "ENV_FILE", None)
    with pytest.raises(ConfigError) as error:
        load_settings()
    assert "CONTENT0_DATABASE_URL" in str(error.value)


def test_the_old_database_path_is_refused_when_written_relative(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)
    with pytest.raises(ValueError):
        make(database_url="sqlite:///data/content0.db")
    with pytest.raises(ValueError):
        make(database_url="sqlite:///./data/../data/content0.db")


def test_the_test_run_does_not_use_the_old_database(settings: Settings) -> None:
    assert config.sqlite_file(settings.database_url) != OLD_DATABASE_FILE.resolve()
    assert "content0.db" not in settings.database_url


def test_outside_local_and_test_zer0_settings_are_required() -> None:
    with pytest.raises(ConfigError) as error:
        check_startup(make(env="staging"))
    message = str(error.value)
    assert "CONTENT0_ZER0_ISSUER" in message and "CONTENT0_ZER0_CLIENT_SECRET" in message
    assert "CONTENT0_SECRET_KEY" in message
    check_startup(make(env="staging", zer0_issuer="https://zer0.example.test", zer0_client_secret="s",
                       secret_key="k"))


def test_developer_mode_refuses_a_non_loopback_host() -> None:
    settings = make(env="local", host="0.0.0.0")
    assert settings.developer_mode is False
    with pytest.raises(ConfigError) as error:
        check_startup(settings)
    assert "CONTENT0_HOST" in str(error.value)
    check_startup(make(env="local", host="127.0.0.1"))


def test_developer_mode_is_off_when_an_issuer_is_set() -> None:
    assert make(env="local", zer0_issuer="https://zer0.example.test").developer_mode is False
    assert make(env="production").developer_mode is False


def test_served_tenants_default_to_the_default_tenant() -> None:
    assert make().served_tenants == ["local"]
    assert make(zer0_tenants="acme, globex").served_tenants == ["acme", "globex"]
    assert make(zer0_tenants="*").served_tenants == ["*"]


def test_fast_model_and_agent_urls() -> None:
    settings = make(llm_model="main", llm_model_fast="fast", agent_urls="tools0=https://t/mcp;sales0=https://s/mcp")
    assert settings.llm_fast_model == "fast"
    assert settings.llm_models == ["main", "fast"]
    assert settings.agent_url_map == {"tools0": "https://t/mcp", "sales0": "https://s/mcp"}


def test_env_example_documents_every_setting() -> None:
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    documented = {line.lstrip("# ").split("=", 1)[0] for line in text.splitlines()
                  if "CONTENT0_" in line and "=" in line}
    expected = {f"CONTENT0_{name.upper()}" for name in Settings.model_fields}
    assert expected - documented == set()
    assert "CONTENT0_AGENT_TOKEN_" in text
    for line in text.splitlines():
        if line.startswith("CONTENT0_LLM_API_KEY") or "SECRET" in line.split("=")[0] or "TOKEN" in line.split("=")[0]:
            if not line.startswith("#") and "=" in line:
                assert line.split("=", 1)[1].strip() == "", f"{line.split('=')[0]} must have no value in .env.example"


def test_serve_refuses_a_database_behind_the_migrations_when_auto_migrate_is_off(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from content0 import cli
    from content0.config import reset_settings
    from content0.db import revision

    upgraded = []
    monkeypatch.setenv("CONTENT0_AUTO_MIGRATE", "false")
    monkeypatch.setattr(revision, "is_at_head", lambda: False)
    monkeypatch.setattr(revision, "upgrade_to_head", lambda: upgraded.append(1))
    reset_settings()
    assert cli.main(["serve"]) == 2
    assert "CONTENT0_AUTO_MIGRATE" in capsys.readouterr().err
    assert upgraded == []


def test_gen_secret_key_prints_a_usable_fernet_key(capsys: pytest.CaptureFixture[str]) -> None:
    from cryptography.fernet import Fernet

    from content0 import cli

    assert cli.main(["gen-secret-key"]) == 0
    key = capsys.readouterr().out.strip()
    assert Fernet(key.encode()).decrypt(Fernet(key.encode()).encrypt(b"x")) == b"x"
