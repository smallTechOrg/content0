"""Which posting services this build has, and how one is built from a key (A222, A223).

Adding Ayrshare means one module implementing ``PostingService`` and one entry here; the core does not change.
"""

from __future__ import annotations

from collections.abc import Callable

from content0.config import Settings
from content0.providers.posting.base import PostingService


def _zernio(settings: Settings, api_key: str, profile_id: str | None) -> PostingService:
    from content0.providers.posting.zernio import ZernioService

    return ZernioService(api_key, settings.zernio_api_base, profile_id=profile_id)


SERVICES: dict[str, Callable[[Settings, str, str | None], PostingService]] = {"zernio": _zernio}
SERVICE_LABELS: dict[str, str] = {"zernio": "Zernio", "ayrshare": "Ayrshare"}


def deployment_key(settings: Settings, service: str) -> str | None:
    """The deployment-wide key from the secret store (single-tenant deployments and local testing)."""
    secret = {"zernio": settings.zernio_api_key, "ayrshare": settings.ayrshare_api_key}.get(service)
    value = secret.get_secret_value().strip() if secret is not None else ""
    return value or None


def build(settings: Settings, service: str, api_key: str, profile_id: str | None = None) -> PostingService:
    if service not in SERVICES:
        raise KeyError(service)
    return SERVICES[service](settings, api_key, profile_id)
