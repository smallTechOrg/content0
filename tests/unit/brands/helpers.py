"""Shared builders for the brand tests: design data, files, a stand-in website (never the internet)."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import httpx

from content0.brands import assets, service, textio
from content0.contracts.api import SaveVersionRequest
from content0.fonts.catalog import bundled_catalog
from content0.tenancy.context import TenantContext
from tests.support.design_fixtures import design_dict

SVG_LOGO = (b'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="100" viewBox="0 0 400 100">'
            b'<rect width="400" height="100" fill="#123456"/></svg>')
PUBLIC_IP = "93.184.216.34"


def bundled_family() -> Any:
    return bundled_catalog()[0]


def bundled_design(**changes: Any) -> dict[str, Any]:
    """The sample design system, naming a bundled family so it can be saved without an upload."""
    data = design_dict()
    family = bundled_family().family
    data["fonts"] = {"families": [family], "on_missing": "fail", "fallback_family": None}
    for role in data["text_roles"].values():
        role["family"] = family
    data.update(changes)
    return data


def font_bytes() -> bytes:
    family = bundled_family()
    return family.path(family.files[0]).read_bytes()


def png_bytes(width: int = 320, height: int = 80) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGBA", (width, height), (10, 20, 30, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


def make_pdf(text: str) -> bytes:
    """A one-page PDF whose text layer is ``text`` (one line)."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 40 700 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def save_request(design: dict[str, Any] | None = None, name: str = "Example Co", **extra: Any) -> SaveVersionRequest:
    return SaveVersionRequest.model_validate(
        {"profile": {"name": name}, "design_system": design or bundled_design(), **extra})


def ready_brand(ctx: TenantContext, name: str = "Example Co") -> str:
    """A brand with both logos and a saved version (the bundled font gets attached by the save)."""
    brand = service.create_brand(ctx, name)
    assets.upload_logo(ctx, brand.id, "light", "light.svg", SVG_LOGO)
    assets.upload_logo(ctx, brand.id, "dark", "dark.png", png_bytes())
    service.save_version(ctx, brand.id, save_request(name=name))
    return brand.id


class FakeWeb:
    """Stand-in for the internet: ``pages`` maps a URL to ``(status, headers, body)`` or a callable.

    Installed over ``textio``'s transport and resolver; records every request as ``(host, path)``."""

    def __init__(self) -> None:
        self.pages: dict[str, Any] = {}
        self.hosts: dict[str, list[str]] = {}
        self.requests: list[tuple[str, str]] = []
        self.targets: list[str] = []

    def html(self, url: str, body: str, status: int = 200, content_type: str = "text/html; charset=utf-8") -> None:
        self.pages[url] = (status, {"content-type": content_type}, body.encode("utf-8"))

    def redirect(self, url: str, to: str, status: int = 302) -> None:
        self.pages[url] = (status, {"location": to}, b"")

    async def resolve(self, host: str, port: int) -> list[str]:
        if host in self.hosts:
            return self.hosts[host]
        if any(httpx.URL(url).host == host for url in self.pages):
            return [PUBLIC_IP]
        raise OSError("unknown host")

    def handler(self, request: httpx.Request) -> httpx.Response:
        host = request.headers["host"]
        self.targets.append(request.url.host)                 # what the connection is made to (the checked IP)
        self.requests.append((host, request.url.path))
        url = f"{request.url.scheme}://{host}{request.url.raw_path.decode()}"
        found = self.pages.get(url) or self.pages.get(url.rstrip("/"))
        if found is None:
            return httpx.Response(404, text="not here")
        if callable(found):
            return found(request)
        status, headers, body = found
        return httpx.Response(status, headers=headers, content=body)

    def install(self, monkeypatch: Any) -> FakeWeb:
        monkeypatch.setattr(textio, "_transport", httpx.MockTransport(self.handler))
        monkeypatch.setattr(textio, "_resolver", self.resolve)
        return self


def long_text(seed: str, words: int = 60) -> str:
    return " ".join(f"{seed}{index}" for index in range(words))


Handler = Callable[[httpx.Request], httpx.Response]
