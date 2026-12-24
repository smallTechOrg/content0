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


def _linkedin(settings: Settings) -> Publisher:
    from content0.providers.zer0.linkedin import LinkedInPagePublisher

    return LinkedInPagePublisher(settings)


# A221: the LinkedIn page publisher is dormant: only an explicit CONTENT0_PUBLISHER=linkedin (with Zer0 lending a
# LinkedIn page, also switched off there by default) turns it on.
def _service_publisher(settings: Settings) -> Publisher:
    from content0.providers.posting.adapters import ServicePublisher

    return ServicePublisher()


def _service_performance(settings: Settings) -> PerformanceSource:
    from content0.providers.posting.adapters import ServicePerformanceSource

    return ServicePerformanceSource()


# A222/A223: "zernio" (the default) is the posting service the tenant connects on Connections; it is "not connected"
# until a key exists. Ayrshare (the documented fallback) would add one entry here and in posting/registry.py.
PUBLISHERS: dict[str, Callable[[Settings], Publisher]] = {
    "none": lambda _settings: NoPublisher(), "linkedin": _linkedin, "zernio": _service_publisher,
}
PERFORMANCE_SOURCES: dict[str, Callable[[Settings], PerformanceSource]] = {
    "none": lambda _settings: NoPerformanceSource(), "zernio": _service_performance,
}
CONNECTION_TARGETS: tuple[str, ...] = ("google", "figma", "linkedin")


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
    """With ``CONTENT0_ZER0_ISSUER`` set, Google Drive and Figma are borrowed from Zer0; without it (developer
    mode) they stay the clean "not connected" stand-ins and upload or paste are the way in."""
    check_provider_settings(settings)
    connections: ConnectionProvider = NoConnections()
    borrowed: list[ContextSourceProvider] = [NotConnectedSources()]
    if settings.zer0_issuer:
        from content0.providers.zer0.connections import Zer0Connections
        from content0.providers.zer0.drive import DriveSources
        from content0.providers.zer0.figma import FigmaSources

        zer0_connections = Zer0Connections(settings)
        connections = zer0_connections
        borrowed = [DriveSources(zer0_connections), FigmaSources(zer0_connections, files)]
    return Providers(
        sources=[StandaloneSources(settings, files), *borrowed],
        connections=connections,
        activity=NoActivity(),
        publisher=PUBLISHERS[settings.publisher](settings),
        performance=PERFORMANCE_SOURCES[settings.performance_source](settings),
    )
