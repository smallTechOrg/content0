"""``Providers``: which implementation serves which need in this deployment."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from content0.config import Settings
from content0.errors import ConfigError
from content0.providers.base import (
    ActivityProvider,
    ConnectionProvider,
    ContextSourceProvider,
    PerformanceSource,
    Publisher,
)
from content0.providers.not_connected import (
    NoActivity,
    NoConnections,
    NoPerformanceSource,
    NoPublisher,
    NotConnectedSources,
)
from content0.providers.standalone import StandaloneSources
from content0.storage.files import FileStore

# The browser-automation implementation (separate work) adds one entry to each when it exists.
PUBLISHERS: dict[str, Callable[[Settings], Publisher]] = {"none": lambda _settings: NoPublisher()}
PERFORMANCE_SOURCES: dict[str, Callable[[Settings], PerformanceSource]] = {
    "none": lambda _settings: NoPerformanceSource(),
}
CONNECTION_TARGETS: tuple[str, ...] = ("google", "figma")


@dataclass
class Providers:
    sources: list[ContextSourceProvider]
    connections: ConnectionProvider
    activity: ActivityProvider
    publisher: Publisher                    # exactly one
    performance: PerformanceSource          # exactly one
    _by_kind: dict[str, ContextSourceProvider] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._by_kind = {kind: provider for provider in self.sources for kind in provider.kinds}

    def source_provider(self, kind: str) -> ContextSourceProvider | None:
        """The provider that serves a source kind, or None for an unknown kind."""
        return self._by_kind.get(kind)

    def needs_connection(self, kind: str) -> bool:
        """True for a source kind whose provider is a not-connected stand-in."""
        return isinstance(self._by_kind.get(kind), NotConnectedSources)


def check_provider_settings(settings: Settings) -> None:
    """Refuse an implementation the registry does not have, listing the known values."""
    if settings.publisher not in PUBLISHERS:
        raise ConfigError("CONTENT0_PUBLISHER names a publisher this build does not have. "
                          f"Known values: {', '.join(sorted(PUBLISHERS))}")
    if settings.performance_source not in PERFORMANCE_SOURCES:
        raise ConfigError("CONTENT0_PERFORMANCE_SOURCE names a performance source this build does not "
                          f"have. Known values: {', '.join(sorted(PERFORMANCE_SOURCES))}")


def build_providers(settings: Settings, files: FileStore) -> Providers:
    check_provider_settings(settings)
    return Providers(
        sources=[StandaloneSources(settings, files), NotConnectedSources()],
        connections=NoConnections(),
        activity=NoActivity(),
        publisher=PUBLISHERS[settings.publisher](settings),
        performance=PERFORMANCE_SOURCES[settings.performance_source](settings),
    )
