"""Keys derived from ``CONTENT0_SECRET_KEY``, one per purpose (HKDF-SHA256), each a Fernet key.

Purposes: ``session`` (the sign-in cookie), ``pending`` (state, nonce and PKCE verifier between start and
callback), ``delegation`` (the person's Zer0 delegation at rest). A value encrypted for one purpose cannot be
read as another. In developer mode without a secret key a fixed local key is used (nothing secret is stored then).
"""

from __future__ import annotations

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from content0.config import Settings

_DEV_SECRET = b"content0-developer-mode-not-secret"

__all__ = ["InvalidToken", "fernet"]


def _master(settings: Settings) -> bytes:
    if settings.secret_key is not None and settings.secret_key.get_secret_value():
        return settings.secret_key.get_secret_value().encode("utf-8")
    return _DEV_SECRET


def fernet(settings: Settings, purpose: str) -> Fernet:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"content0", info=f"content0:{purpose}".encode()) \
        .derive(_master(settings))
    return Fernet(base64.urlsafe_b64encode(key))
