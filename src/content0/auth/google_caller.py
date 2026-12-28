"""Cloud Scheduler signs in to ``/internal/*`` with a Google-signed ID token (A238).

Its job carries the token of one service account without any role, so there is no shared secret to copy into the job.
Accepted only when Google signed it, for this deployment's address, for exactly that account.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from content0.auth.zer0 import SKEW_S, Zer0Client, Zer0Error, _num, _parse

GOOGLE = "https://accounts.google.com"
_client: Zer0Client | None = None
_lock = threading.Lock()


def _keys() -> Zer0Client:
    """Google publishes its signing keys the way every OpenID issuer does; the client caches them."""
    global _client
    with _lock:
        if _client is None:
            _client = Zer0Client(GOOGLE)
        return _client


def set_client(client: Zer0Client | None) -> None:
    """Install a client (tests install a fake Google), or forget it."""
    global _client
    with _lock:
        _client = client


def is_from(token: str, *, account: str, audience: str, now: Callable[[], float] = time.time) -> bool:
    """Whether this is Google's token for the service account ``account``, meant for ``audience``."""
    try:
        header, claims, signed, signature = _parse(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
            return False
        # cheap checks first: a stranger's token never makes content0 fetch keys
        if claims.get("iss") not in (GOOGLE, "accounts.google.com") or claims.get("aud") != audience \
                or claims.get("email") != account or claims.get("email_verified") is not True:
            return False
        expires, issued = _num(claims, "exp", required=True), _num(claims, "iat", required=True)
        if expires <= now() - SKEW_S or issued > now() + SKEW_S:
            return False
        _keys().key_for(kid).verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
        return True
    except (Zer0Error, InvalidSignature):
        return False
