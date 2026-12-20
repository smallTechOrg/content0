"""Process-wide wiring. Routes and job handlers both get their collaborators here."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from content0.config import Settings, get_settings
from content0.contracts.render import RenderEnginePort
from content0.llm.client import LLMClient
from content0.providers.registry import Providers
from content0.storage.files import FileStore


@dataclass
class Deps:
    settings: Settings
    llm: LLMClient
    engine: RenderEnginePort        # render/engine.py :: RenderEngine (or a fake in tests)
    files: FileStore
    providers: Providers


_deps: Deps | None = None
_lock = threading.Lock()


def build_deps(settings: Settings | None = None) -> Deps:
    """The real collaborators for these settings. Raises ``ConfigError`` for an unknown provider value."""
    from content0.llm.openai_compat import OpenAICompatClient
    from content0.providers.registry import build_providers
    from content0.render.engine import RenderEngine
    from content0.storage.files import LocalFileStore

    settings = settings or get_settings()
    if settings.files_backend != "local":
        raise NotImplementedError("CONTENT0_FILES_BACKEND=gcs arrives in phase 5")
    files = LocalFileStore(settings.files_dir)
    return Deps(settings=settings, llm=OpenAICompatClient(settings), engine=RenderEngine(settings, files),
                files=files, providers=build_providers(settings, files))


def get_deps() -> Deps:
    """Built once per process."""
    global _deps
    if _deps is None:
        with _lock:
            if _deps is None:
                _deps = build_deps()
    return _deps


def reset_deps(deps: Deps | None = None) -> None:
    """Forget the wiring, or install the given one (tests install fakes here)."""
    global _deps
    with _lock:
        _deps = deps
