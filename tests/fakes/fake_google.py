"""A fake Google Drive v3 API (``httpx.MockTransport``): file metadata, export of Google-native files and ``alt=media``
downloads. Install it with ``tests.fakes.fake_figma.install_apis``.

Files are readable by a token ``google-token-for-<sub>`` (what ``FakeZer0`` lends) when ``shared_with`` holds that
sub, or is ``None`` (shared with everyone).
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import httpx

DOC_ID = "1DocBrandNotes0123456789"
SHEET_ID = "1SheetPalette0123456789"
DOCX_ID = "1DocxGuide0123456789abc"
IMAGE_ID = "1ImageOnly0123456789abc"
PRIVATE_ID = "1PrivateDoc0123456789ab"

DOC_TEXT = ("Smalltech brand notes\nWe help small teams launch. The voice is warm and plain.\n"
            "Gold Master #C9903C is the accent.")


def docx_bytes(paragraphs: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


@dataclass
class DriveFile:
    name: str
    mime: str
    content: bytes
    shared_with: set[str] | None = None


class FakeGoogle:
    hosts = frozenset({"www.googleapis.com"})

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.files: dict[str, DriveFile] = {
            DOC_ID: DriveFile("Brand notes", "application/vnd.google-apps.document", DOC_TEXT.encode()),
            SHEET_ID: DriveFile("Palette", "application/vnd.google-apps.spreadsheet",
                                b"name,hex\nGold Master,#C9903C\nInk,#14213D\n"),
            DOCX_ID: DriveFile("Guide.docx",
                               "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               docx_bytes(["Smalltech guide", "Headlines are set in Montserrat Bold."])),
            IMAGE_ID: DriveFile("photo.jpg", "image/jpeg", b"\xff\xd8\xff"),
            PRIVATE_ID: DriveFile("Secret", "application/vnd.google-apps.document", b"secret", shared_with=set()),
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer google-token-for-"):
            return httpx.Response(401, json={"error": {"code": 401, "message": "Invalid Credentials"}})
        sub = auth.removeprefix("Bearer google-token-for-")
        parts = url.path.split("/")                    # ['', 'drive', 'v3', 'files', id, 'export'?]
        if parts[1:4] != ["drive", "v3", "files"] or len(parts) < 5:
            return httpx.Response(404, json={"error": {"code": 404}})
        found = self.files.get(parts[4])
        if found is None or (found.shared_with is not None and sub not in found.shared_with):
            return httpx.Response(404, json={"error": {"code": 404, "message": f"File not found: {parts[4]}."}})
        if len(parts) == 6 and parts[5] == "export":
            if not found.mime.startswith("application/vnd.google-apps."):
                return httpx.Response(403, json={"error": {"code": 403, "message": "Export only supports Docs"}})
            return httpx.Response(200, content=found.content, headers={"content-type": query.get("mimeType", "")})
        if query.get("alt") == "media":
            if found.mime.startswith("application/vnd.google-apps."):
                return httpx.Response(403, json={"error": {"code": 403, "message": "Use export"}})
            return httpx.Response(200, content=found.content, headers={"content-type": found.mime})
        return httpx.Response(200, json={"id": parts[4], "name": found.name, "mimeType": found.mime})
