"""Fonts and logos (api.md). Mounted under ``/api``. (Slice P1-A adds the routes.)

Declare paths without the ``/api`` prefix, take the context from ``require_viewer`` /
``require_editor`` / ``require_admin`` and answer with ``api.envelope.ok(...)``.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["brand_assets"])
