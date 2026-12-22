"""Google Docs, Sheets, Slides and Drive files as brand sources (kind ``google_doc``), read with a Drive token
borrowed from Zer0 (``google:drive.read``; Docs are read through Drive's export, identity.md E.4).

Google-native files are exported as text (Sheets as CSV, the first sheet); PDF, Word, TXT and MD files are
downloaded and read with the same text extraction as uploads.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from typing import Any
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

import anyio
import httpx

from content0.brands import textio
from content0.clock import utc_now
from content0.errors import AppError
from content0.logging import get_logger
from content0.providers.base import BorrowedToken, ConnectionState, SourceContent, SourceError, SourceRef
from content0.providers.zer0 import http
from content0.providers.zer0.connections import Zer0Connections
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

API = "https://www.googleapis.com/drive/v3/files"
DOC = "application/vnd.google-apps.document"
SHEET = "application/vnd.google-apps.spreadsheet"
SLIDES = "application/vnd.google-apps.presentation"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXPORTS: dict[str, str] = {DOC: "text/plain", SLIDES: "text/plain", SHEET: "text/csv"}
DOWNLOADS: dict[str, str] = {"application/pdf": "drive.pdf", "text/plain": "drive.txt",
                             "text/markdown": "drive.md", "text/x-markdown": "drive.md", DOCX: "drive.docx"}
UNSUPPORTED = ("This kind of Drive file cannot be read. Use a Google Doc, Sheet or Slides, or a PDF, Word, TXT "
               "or MD file.")
_ID = re.compile(r"^[A-Za-z0-9_-]{10,}$")
_DOCS_PATH = re.compile(r"^/(document|spreadsheets|presentation)/(?:u/\d+/)?d/([A-Za-z0-9_-]{10,})")
_FILE_PATH = re.compile(r"^/(?:u/\d+/)?file/d/([A-Za-z0-9_-]{10,})")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def drive_file_id(link: str) -> str:
    """The Drive file id of a Docs, Sheets, Slides or Drive link. Raises ``SourceError``."""
    parts = urlsplit((link or "").strip())
    host = (parts.hostname or "").lower()
    if host == "docs.google.com":
        match = _DOCS_PATH.match(parts.path)
        if match:
            return match.group(2)
    if host == "drive.google.com":
        match = _FILE_PATH.match(parts.path)
        if match:
            return match.group(1)
        found = parse_qs(parts.query).get("id", [""])[0]
        if _ID.match(found):
            return found
    raise SourceError("fetch_failed", "This is not a Google Docs, Sheets, Slides or Drive file link.",
                      hint="Copy the link from the file's Share button.")


def docx_to_text(data: bytes) -> str:
    """The paragraphs of a Word document. Raises ``ValueError`` when there are none."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > http.MAX_BYTES:
                raise ValueError("The Word document is too large to read.")
            root = ET.fromstring(archive.read(info))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError("The Word document could not be read.") from exc
    paragraphs = []
    for paragraph in root.iter(f"{_W}p"):
        text = "".join(node.text or "" for node in paragraph.iter() if node.tag in (f"{_W}t", f"{_W}tab"))
        if text.strip():
            paragraphs.append(text.strip())
    text = "\n".join(paragraphs).strip()
    if not text:
        raise ValueError("No readable text was found in the Word document.")
    return text[: textio.MAX_TEXT_CHARS]


def _bytes_to_text(name: str, data: bytes) -> str:
    if name.endswith(".docx"):
        return docx_to_text(data)
    return textio.file_to_text(name, data)


def _problem(status: int, token: BorrowedToken) -> SourceError:
    who = token.account or "the Google account Zer0 lends"
    if status in (403, 404):
        return SourceError("fetch_failed", f"This file is not shared with {who}, or it no longer exists.",
                           hint=f"Share the file with {who} (viewer is enough), then read it again.")
    if status == 401:
        return SourceError("connection_unavailable", "Google did not accept the access Zer0 lent. Try again shortly.",
                           status=503)
    return SourceError("connection_unavailable", f"Google Drive answered with an error ({status}). Try again shortly.",
                       status=503)


class DriveSources:
    """``ContextSourceProvider`` for ``google_doc`` through Zer0."""

    kinds: frozenset[str] = frozenset({"google_doc"})

    def __init__(self, connections: Zer0Connections) -> None:
        self.connections = connections

    def state(self, ctx: TenantContext) -> ConnectionState:
        return self.connections.state(ctx, "google")

    async def fetch(self, ctx: TenantContext, source: SourceRef) -> SourceContent:
        file_id = drive_file_id(source.locator or "")
        token = await self.connections.access_token(ctx, "google", ["google:drive.read"],
                                                    on_behalf_of=source.on_behalf_of)
        headers = token.headers()
        try:
            async with http.client() as client:
                meta = await http.get(client, f"{API}/{file_id}", headers=headers,
                                      params={"fields": "id,name,mimeType,size", "supportsAllDrives": "true"})
                if meta.status_code != 200:
                    raise _problem(meta.status_code, token)
                info: dict[str, Any] = meta.json() if meta.content else {}
                mime = str(info.get("mimeType") or "")
                name = str(info.get("name") or "Google file")
                if mime in EXPORTS:
                    body = await http.get(client, f"{API}/{file_id}/export", headers=headers,
                                          params={"mimeType": EXPORTS[mime]})
                    reader = "drive.csv.txt" if mime == SHEET else "drive.txt"
                elif mime in DOWNLOADS:
                    body = await http.get(client, f"{API}/{file_id}", headers=headers,
                                          params={"alt": "media", "supportsAllDrives": "true"})
                    reader = DOWNLOADS[mime]
                else:
                    raise SourceError("fetch_failed", UNSUPPORTED)
                if body.status_code != 200:
                    raise _problem(body.status_code, token)
        except http.TooLarge as exc:
            raise SourceError("fetch_failed", "This file is too large to read (over 20 MB).") from exc
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("drive_fetch_failed", error=type(exc).__name__)
            raise SourceError("connection_unavailable", "Google Drive could not be reached. Try again shortly.",
                              status=503) from exc
        try:
            text = await anyio.to_thread.run_sync(_bytes_to_text, reader, body.content)
        except ValueError as exc:
            raise SourceError("fetch_failed", str(exc)) from exc
        except AppError as exc:
            raise SourceError("fetch_failed", exc.message) from exc
        text = text[: textio.MAX_TEXT_CHARS]
        title = source.title if source.title and source.title != source.locator else name
        harvest = {"origin": "google_drive", "drive_file_id": file_id, "name": name, "mime_type": mime,
                   "google_email": token.account}
        log.info("drive_source_read", mime=mime, chars=len(text))
        return SourceContent(title=title[:300], text=text, harvest=harvest, fetched_at=utc_now(),
                             content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest())
