"""Text from HTML, PDF and files; the guarded fetch. Ported from the old app/sources.py."""

from __future__ import annotations

import asyncio
import html as html_lib
import io
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from content0.errors import AppError
from content0.providers.base import SourceError

MAX_TEXT_CHARS = 200_000            # per source (data.md)
FETCH_TIMEOUT_S = 15.0
FETCH_MAX_BYTES = 5 * 1024 * 1024
FETCH_MAX_REDIRECTS = 5
MIN_PAGE_CHARS = 80
USER_AGENT = "Mozilla/5.0 (compatible; content-import/1.0)"
TEXT_EXTENSIONS: tuple[str, ...] = (".txt", ".md", ".markdown")
UPLOAD_EXTENSIONS: tuple[str, ...] = (".pdf", *TEXT_EXTENSIONS)
UNSUPPORTED_MESSAGE = "This file type is not supported. Use PDF, TXT or MD."

Resolver = Callable[[str, int], Awaitable[list[str]]]

# Test seams: a stand-in transport (never the internet in tests) and a stand-in name resolver.
_transport: httpx.AsyncBaseTransport | None = None
_resolver: Resolver | None = None

_DROPPED_BLOCKS = re.compile(
    r"(?is)<(head|title|script|style|noscript|svg|nav|footer|header|form|aside|template)\b.*?</\1\s*>")
_COMMENTS = re.compile(r"(?s)<!--.*?-->")
_MAIN_BLOCK = re.compile(r"(?is)<(article|main)\b.*?</\1\s*>")
_BREAKS = re.compile(r"(?i)</(p|div|h[1-6]|li|tr|section|blockquote|ul|ol|table)\s*>|<br\s*/?>")
_TAGS = re.compile(r"(?s)<[^>]+>")
_TITLE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")


def html_title(html: str) -> str:
    """The page title as plain text ("" when there is none)."""
    match = _TITLE.search(html)
    if not match:
        return ""
    return html_lib.unescape(re.sub(r"\s+", " ", _TAGS.sub(" ", match.group(1)))).strip()[:300]


def html_to_text(html: str) -> str:
    """Readable text of a page: scripts, styles and page chrome dropped; ``<main>``/``<article>`` preferred."""
    raw = _COMMENTS.sub(" ", html)
    raw = _DROPPED_BLOCKS.sub(" ", raw)
    main = _MAIN_BLOCK.search(raw)
    if main and len(main.group(0)) > 500:
        raw = main.group(0)
    raw = _BREAKS.sub("\n", raw)
    text = html_lib.unescape(_TAGS.sub(" ", raw))
    text = re.sub(r"[ \t\xa0\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:MAX_TEXT_CHARS]


def pdf_to_text(data: bytes) -> str:
    """Text of every page. Raises ``ValueError`` with a plain sentence when the bytes are not a readable PDF."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("The PDF is password protected.")
        pages = [(page.extract_text() or "") for page in reader.pages]
    except ValueError:
        raise
    except Exception as exc:  # pypdf raises many low-level errors on corrupt input
        raise ValueError("The PDF could not be read.") from exc
    return "\n\n".join(pages).strip()[:MAX_TEXT_CHARS]


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def file_to_text(name: str, data: bytes) -> str:
    """PDF, TXT or MD bytes to text. Raises ``AppError(code="unsupported_file", status=415)`` otherwise.

    Raises ``ValueError`` (a plain sentence) when the type is fine but no text can be read."""
    lower = name.lower().strip()
    if lower.endswith(".pdf"):
        if not data.lstrip()[:5].startswith(b"%PDF"):
            raise AppError("unsupported_file", "This file is not a PDF.", "Use PDF, TXT or MD.", 415)
        text = pdf_to_text(data)
        if not text.strip():
            raise ValueError("No readable text was found in the PDF (scanned documents are not supported).")
    elif lower.endswith(TEXT_EXTENSIONS):
        if b"\x00" in data[:4096] and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            raise AppError("unsupported_file", "This file is not plain text.", "Use PDF, TXT or MD.", 415)
        text = decode_text(data)
        if not text.strip():
            raise ValueError("The file is empty.")
    else:
        raise AppError("unsupported_file", UNSUPPORTED_MESSAGE, None, 415)
    return text.replace("\x00", "").strip()[:MAX_TEXT_CHARS]


# --- the guarded fetch ---------------------------------------------------------------------------------

def _blocked(message: str = "This address cannot be read: it points at a private or local network.") -> SourceError:
    return SourceError("source_blocked", message, hint="Use a public web address.")


def is_public_address(address: str) -> bool:
    """False for loopback, link-local, private, reserved, multicast and unspecified addresses."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global) and not (ip.is_multicast or ip.is_loopback or ip.is_link_local or ip.is_private
                                       or ip.is_reserved or ip.is_unspecified)


def check_url(url: str) -> str:
    """The normalised URL when it is http(s) with a host that is not literally local or private.

    No name lookup happens here (that is done per hop by ``safe_fetch``). Raises ``SourceError``."""
    candidate = url.strip()
    parts = urlsplit(candidate)
    if parts.scheme.lower() not in ("http", "https"):
        raise SourceError("validation_error", "Give a web address that starts with http:// or https://.")
    try:
        host = (parts.hostname or "").rstrip(".").lower()
        _port = parts.port
    except ValueError as exc:
        raise SourceError("validation_error", "This web address is not valid.") from exc
    if not host:
        raise SourceError("validation_error", "This web address has no host name.")
    if parts.username or parts.password:
        raise _blocked("Web addresses with a user name or password are not read.")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise _blocked()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path or "/", parts.query, ""))
    if not is_public_address(host):
        raise _blocked()
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path or "/", parts.query, ""))


async def _system_resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


async def _resolve_public(host: str, port: int) -> str:
    """One address of the host, after checking that every address it resolves to is public."""
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        try:
            addresses = await (_resolver or _system_resolve)(host, port)
        except OSError as exc:
            raise SourceError("fetch_failed", f"The address {host} could not be found.") from exc
    if not addresses:
        raise SourceError("fetch_failed", f"The address {host} could not be found.")
    if not all(is_public_address(address) for address in addresses):
        raise _blocked()
    v4 = [address for address in addresses if ":" not in address]
    return (v4 or addresses)[0]


async def _get_once(client: httpx.AsyncClient, url: str) -> tuple[int, httpx.Headers, bytes]:
    """One request, pinned to the checked address so a second name lookup cannot change the target."""
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    address = await _resolve_public(host, port)
    literal = f"[{address}]" if ":" in address else address
    default_port = port == (443 if parts.scheme == "https" else 80)
    pinned = urlunsplit((parts.scheme, literal if default_port else f"{literal}:{port}", parts.path or "/",
                         parts.query, ""))
    host_header = host if default_port else f"{host}:{port}"
    request = client.build_request("GET", pinned, headers={"Host": host_header},
                                   extensions={"sni_hostname": host})
    response = await client.send(request, stream=True)
    try:
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > FETCH_MAX_BYTES:
            raise SourceError("fetch_failed", "The page is larger than 5 MB.")
        body = bytearray()
        if response.status_code < 300 or response.status_code >= 400:
            async for piece in response.aiter_bytes():
                body.extend(piece)
                if len(body) > FETCH_MAX_BYTES:
                    raise SourceError("fetch_failed", "The page is larger than 5 MB.")
        return response.status_code, response.headers, bytes(body)
    finally:
        await response.aclose()


async def safe_fetch(url: str) -> tuple[str, bytes, str]:
    """(final URL, body, content type). http and https only; at most 5 redirects, each hop re-checked;
    loopback, link-local and private hosts refused with ``source_blocked``; 15 s; 5 MB."""
    current = check_url(url)
    try:
        async with asyncio.timeout(FETCH_TIMEOUT_S):
            async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_S, follow_redirects=False, transport=_transport,
                                         trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
                for _hop in range(FETCH_MAX_REDIRECTS + 1):
                    status, headers, body = await _get_once(client, current)
                    if status in (301, 302, 303, 307, 308):
                        location = headers.get("location")
                        if not location:
                            raise SourceError("fetch_failed", "The page redirects to nowhere.")
                        current = check_url(urljoin(current, location))
                        continue
                    if status >= 400:
                        raise SourceError("fetch_failed", f"The page answered with HTTP {status}.")
                    content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    return current, body, content_type
                raise SourceError("fetch_failed", "The page redirects too many times.")
    except SourceError as exc:
        if exc.code == "validation_error":       # a redirect to something that is not a web address
            raise SourceError("fetch_failed", "The page redirects to an address that cannot be read.") from exc
        raise
    except TimeoutError as exc:
        raise SourceError("fetch_failed", "The page did not answer within 15 seconds.") from exc
    except httpx.TimeoutException as exc:
        raise SourceError("fetch_failed", "The page did not answer within 15 seconds.") from exc
    except httpx.HTTPError as exc:
        raise SourceError("fetch_failed", f"The page could not be reached ({type(exc).__name__}).") from exc


def body_to_text(url: str, body: bytes, content_type: str) -> tuple[str, str]:
    """(title, text) of a fetched page or PDF. Raises ``SourceError`` when nothing readable is in it."""
    if content_type == "application/pdf" or (urlsplit(url).path.lower().endswith(".pdf") and body[:5] == b"%PDF-"):
        try:
            text = pdf_to_text(body)
        except ValueError as exc:
            raise SourceError("fetch_failed", str(exc)) from exc
        title = urlsplit(url).path.rsplit("/", 1)[-1]
    elif content_type in ("", "text/html", "application/xhtml+xml", "text/plain", "text/markdown"):
        raw = decode_text(body)
        if content_type in ("text/plain", "text/markdown"):
            title, text = "", raw.strip()[:MAX_TEXT_CHARS]
        else:
            title, text = html_title(raw), html_to_text(raw)
    else:
        raise SourceError("fetch_failed", f"The address holds {content_type}, not a page or a PDF.")
    if len(text) < MIN_PAGE_CHARS:
        raise SourceError("fetch_failed",
                          "The page had almost no readable text (it may need JavaScript or a login).")
    return title, text
