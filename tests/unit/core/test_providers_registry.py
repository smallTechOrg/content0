from __future__ import annotations

import asyncio

import pytest

from content0.config import Settings
from content0.contracts.api import ChannelPack
from content0.deps import build_deps
from content0.errors import ConfigError
from content0.providers.base import PublishRequest, SourceError, SourceRef
from content0.providers.not_connected import NoPerformanceSource, NoPublisher
from content0.providers.registry import build_providers
from content0.storage.files import LocalFileStore
from content0.tenancy.context import TenantContext


def providers_for(tmp_path, **overrides):  # type: ignore[no-untyped-def]
    settings = Settings(_env_file=None, **overrides)
    return build_providers(settings, LocalFileStore(tmp_path))


def test_the_default_publisher_is_zernio_and_not_connected_without_a_key(tmp_path, alpha: TenantContext) -> None:  # type: ignore[no-untyped-def]
    providers = providers_for(tmp_path)
    assert providers.publisher.key == "zernio" and providers.performance.key == "zernio"
    assert providers.publisher.state(alpha).state == "not_connected"
    assert "Zernio" in providers.publisher.state(alpha).reason
    assert providers.performance.state(alpha).state == "not_connected"


def test_the_registry_installs_no_publisher_in_state_not_connected(tmp_path, alpha: TenantContext) -> None:  # type: ignore[no-untyped-def]
    providers = providers_for(tmp_path, publisher="none")
    assert isinstance(providers.publisher, NoPublisher)
    assert providers.publisher.key == "none"
    state = providers.publisher.state(alpha)
    assert state.state == "not_connected"
    assert state.reason == ("No publisher is connected. Post from the ready-to-post pack and mark the post as "
                            "published.")


def test_the_registry_installs_no_performance_source_in_state_not_connected(tmp_path, alpha: TenantContext) -> None:  # type: ignore[no-untyped-def]
    providers = providers_for(tmp_path, performance_source="none")
    assert isinstance(providers.performance, NoPerformanceSource)
    assert providers.performance.key == "none"
    state = providers.performance.state(alpha)
    assert state.state == "not_connected"
    assert state.reason == "No performance source is connected. Type the numbers in or import a CSV."
    assert asyncio.run(providers.performance.fetch(alpha, [])) == []


def test_no_publisher_answers_failed_and_not_retryable_if_it_is_ever_called(alpha: TenantContext) -> None:
    pack = ChannelPack(channel="x", label="X", caption="Hi", hashtags=[], chars=2, limit=280, size_key="x_landscape",
                       width=1600, height=900, files=[], notes=[], zip_url="/api/posts/po_1/pack.zip?channel=x")
    request = PublishRequest(publication_id="pub_1", post_id="po_1", account=None, pack=pack, idempotency_key="k1")
    result = asyncio.run(NoPublisher().publish(alpha, request))
    assert (result.status, result.retryable) == ("failed", False)
    assert result.error is not None and result.error.code == "publisher_not_connected"
    assert result.url is None


@pytest.mark.parametrize(("field", "variable"), [("publisher", "CONTENT0_PUBLISHER"),
                                                 ("performance_source", "CONTENT0_PERFORMANCE_SOURCE")])
def test_an_unknown_implementation_is_refused_listing_the_known_values(tmp_path, field: str, variable: str) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ConfigError) as error:
        providers_for(tmp_path, **{field: "linkedin_api"})
    message = str(error.value)
    assert variable in message and "none" in message
    assert "linkedin_api" not in message


def test_start_up_refuses_an_unknown_publisher(monkeypatch: pytest.MonkeyPatch) -> None:
    from content0.api.app import create_app
    from content0.config import reset_settings
    from content0.deps import reset_deps

    monkeypatch.setenv("CONTENT0_PUBLISHER", "buffer")
    reset_settings()
    reset_deps()
    with pytest.raises(ConfigError) as error:
        create_app()
    assert "CONTENT0_PUBLISHER" in str(error.value)
    with pytest.raises(ConfigError):
        build_deps()


def test_the_serve_command_exits_non_zero_on_an_unknown_publisher(monkeypatch: pytest.MonkeyPatch, capsys) -> None:  # type: ignore[no-untyped-def]
    from content0 import cli
    from content0.config import reset_settings
    from content0.deps import reset_deps

    monkeypatch.setenv("CONTENT0_PUBLISHER", "buffer")
    reset_settings()
    reset_deps()
    assert cli.main(["serve"]) == 2
    assert "CONTENT0_PUBLISHER" in capsys.readouterr().err


def test_providers_expose_exactly_one_publisher_and_one_performance_source(tmp_path) -> None:  # type: ignore[no-untyped-def]
    providers = providers_for(tmp_path)
    public = {name for name in vars(providers) if not name.startswith("_")}
    assert public == {"sources", "connections", "activity", "publisher", "performance"}


def test_source_kinds_are_served_by_standalone_or_not_connected_providers(tmp_path, alpha: TenantContext) -> None:  # type: ignore[no-untyped-def]
    providers = providers_for(tmp_path)
    for kind in ("paste", "upload", "url", "website"):
        assert providers.source_provider(kind) is not None and not providers.needs_connection(kind)
    for kind in ("google_doc", "figma"):
        provider = providers.source_provider(kind)
        assert provider is not None and providers.needs_connection(kind)
        assert provider.state(alpha).state == "not_connected" and providers.needs_connection(kind, alpha)
        with pytest.raises(SourceError) as error:
            asyncio.run(provider.fetch(alpha, SourceRef(kind=kind, locator=(
                "https://www.figma.com/design/FgAnything0123456789/x" if kind == "figma" else "https://example.test/doc"))))
        assert error.value.code == "needs_connection"
    assert providers.source_provider("dropbox") is None
    google, figma = (providers.connections.state(alpha, target) for target in ("google", "figma"))
    assert (google.state, google.reason) == ("not_connected", "Connections come through Zer0 (phase 3)")
    assert figma.state == "not_connected" and "Paste a Figma access token" in figma.reason    # A232
    assert asyncio.run(providers.activity.recent(alpha, None, 5)) == []  # type: ignore[arg-type]
