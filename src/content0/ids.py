"""Opaque ids: a table prefix plus 20 random base32 characters (A39)."""

from __future__ import annotations

import secrets

_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"
ID_RANDOM_CHARS = 20


def new_id(prefix: str) -> str:
    """Return ``prefix`` followed by 20 random base32 characters (100 bits)."""
    return prefix + "".join(secrets.choice(_ALPHABET) for _ in range(ID_RANDOM_CHARS))
