"""A fake Figma REST API (``httpx.MockTransport``) with one brand file, and the router that installs it (and the fake
Drive) behind ``content0.providers.zer0.http.HTTP_FACTORY``.

The file: colour styles Gold Master (#C9903C) and Ink (#14213D); text styles Headline/H1 (Montserrat 700, 64 px,
line height 110%, upper case), Body/Regular (Inter 400, 18 px, line height 28 px) and Label/Caps (Inter 600, 14 px,
letter spacing 1.4 px, upper case); variables (collection Brand, modes Light and Dark): brand/flame #E4572E, the alias
text/ink -> Ink's colour, space/md 16; components Logo / Primary (dark ink) and Logo / Reversed (white); frames Cover
and Quote post with text layers. ``variables_forbidden`` makes the variables API answer 403 (non-Enterprise plans).

Like Figma, ``GET /v1/files/<key>?depth=2`` names only the styles and components its first two levels use (here:
no style, since no node of those levels carries one, and the logo components), while ``/v1/files/<key>/styles``
and ``/components`` list the file's own; ``library_forbidden`` makes those two answer 403.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from content0.providers.zer0 import http
from tests.unit.brands.helpers import png_bytes

FILE_KEY = "FgBrandKit0123456789"
FILE_URL = f"https://www.figma.com/design/{FILE_KEY}/Brand-Kit"
EXPORT_HOST = "figma-exports.test"


def rgb(hex_value: str) -> dict[str, float]:
    return {"r": int(hex_value[1:3], 16) / 255, "g": int(hex_value[3:5], 16) / 255, "b": int(hex_value[5:7], 16) / 255,
            "a": 1}


def solid(hex_value: str) -> list[dict[str, Any]]:
    return [{"type": "SOLID", "visible": True, "color": rgb(hex_value)}]


def text_layer(node_id: str, characters: str) -> dict[str, Any]:
    return {"id": node_id, "name": characters[:20], "type": "TEXT", "characters": characters, "fills": solid("#14213D")}


def logo_svg(fill: str) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="60" viewBox="0 0 240 60">'
            f'<rect width="240" height="60" fill="{fill}"/><script>alert(1)</script></svg>').encode()


class FakeFigma:
    hosts = frozenset({"api.figma.com", EXPORT_HOST})

    def __init__(self) -> None:
        self.variables_forbidden = False
        self.library_forbidden = False
        self.requests: list[httpx.Request] = []
        self.files: dict[str, dict[str, Any]] = {FILE_KEY: self._file()}
        self.nodes = self._nodes()

    # ------------------------------------------------------------------ the file
    def _file(self) -> dict[str, Any]:
        return {
            "name": "Smalltech Brand Kit",
            "document": {"id": "0:0", "type": "DOCUMENT", "children": [{
                "id": "0:1", "name": "Brand", "type": "CANVAS", "children": [
                    {"id": "10:1", "name": "Cover", "type": "FRAME"},
                    {"id": "10:2", "name": "Quote post", "type": "FRAME"},
                    {"id": "20:1", "name": "Logo / Primary", "type": "COMPONENT"},
                    {"id": "20:2", "name": "Logo / Reversed", "type": "COMPONENT"},
                ]}]},
            "styles": {
                "1:1": {"key": "s1", "name": "Gold Master", "styleType": "FILL"},
                "1:2": {"key": "s2", "name": "Ink", "styleType": "FILL"},
                "1:3": {"key": "s3", "name": "Headline/H1", "styleType": "TEXT"},
                "1:4": {"key": "s4", "name": "Body/Regular", "styleType": "TEXT"},
                "1:5": {"key": "s5", "name": "Label/Caps", "styleType": "TEXT"},
                "1:6": {"key": "s6", "name": "Soft shadow", "styleType": "EFFECT"},
            },
            "components": {"20:1": {"key": "c1", "name": "Logo / Primary"},
                           "20:2": {"key": "c2", "name": "Logo / Reversed"}},
        }

    def _nodes(self) -> dict[str, dict[str, Any]]:
        return {
            "1:1": {"id": "1:1", "name": "Gold Master", "type": "RECTANGLE", "fills": solid("#C9903C")},
            "1:2": {"id": "1:2", "name": "Ink", "type": "RECTANGLE", "fills": solid("#14213D")},
            "1:3": {"id": "1:3", "name": "Headline/H1", "type": "TEXT", "characters": "Aa", "style": {
                "fontFamily": "Montserrat", "fontWeight": 700, "fontSize": 64, "lineHeightUnit": "FONT_SIZE_%",
                "lineHeightPercentFontSize": 110, "letterSpacing": 0, "textCase": "UPPER"}},
            "1:4": {"id": "1:4", "name": "Body/Regular", "type": "TEXT", "characters": "Aa", "style": {
                "fontFamily": "Inter", "fontWeight": 400, "fontSize": 18, "lineHeightUnit": "PIXELS",
                "lineHeightPx": 28, "letterSpacing": 0}},
            "1:5": {"id": "1:5", "name": "Label/Caps", "type": "TEXT", "characters": "Aa", "style": {
                "fontFamily": "Inter", "fontWeight": 600, "fontSize": 14, "lineHeightUnit": "INTRINSIC_%",
                "letterSpacing": 1.4, "textCase": "UPPER"}},
            "10:1": {"id": "10:1", "name": "Cover", "type": "FRAME", "fills": solid("#14213D"),
                     "absoluteBoundingBox": {"x": 0, "y": 0, "width": 1080, "height": 1080},
                     "children": [text_layer("10:11", "Small teams, big launches"),
                                  text_layer("10:12", "smalltech.in")]},
            "10:2": {"id": "10:2", "name": "Quote post", "type": "FRAME", "fills": solid("#F2F2F2"),
                     "absoluteBoundingBox": {"x": 1200, "y": 0, "width": 1080, "height": 1350},
                     "children": [text_layer("10:21", "Ship the boring parts first."),
                                  {"id": "10:22", "name": "hidden", "type": "TEXT", "visible": False,
                                   "characters": "Never shown"}]},
            "20:1": {"id": "20:1", "name": "Logo / Primary", "type": "COMPONENT",
                     "children": [{"id": "20:11", "name": "mark", "type": "VECTOR", "fills": solid("#14213D")}]},
            "20:2": {"id": "20:2", "name": "Logo / Reversed", "type": "COMPONENT",
                     "children": [{"id": "20:21", "name": "mark", "type": "VECTOR", "fills": solid("#FFFFFF")}]},
        }

    def _variables(self) -> dict[str, Any]:
        return {"status": 200, "error": False, "meta": {
            "variableCollections": {"VC:1": {"id": "VC:1", "name": "Brand", "defaultModeId": "M:1",
                                             "modes": [{"modeId": "M:1", "name": "Light"},
                                                       {"modeId": "M:2", "name": "Dark"}]}},
            "variables": {
                "V:1": {"id": "V:1", "name": "brand/flame", "resolvedType": "COLOR", "variableCollectionId": "VC:1",
                        "valuesByMode": {"M:1": rgb("#E4572E"), "M:2": rgb("#FF7A50")}},
                "V:2": {"id": "V:2", "name": "base/ink", "resolvedType": "COLOR", "variableCollectionId": "VC:1",
                        "valuesByMode": {"M:1": rgb("#14213D"), "M:2": rgb("#FFFFFF")}},
                "V:3": {"id": "V:3", "name": "text/ink", "resolvedType": "COLOR", "variableCollectionId": "VC:1",
                        "valuesByMode": {"M:1": {"type": "VARIABLE_ALIAS", "id": "V:2"},
                                         "M:2": {"type": "VARIABLE_ALIAS", "id": "V:2"}}},
                "V:4": {"id": "V:4", "name": "space/md", "resolvedType": "FLOAT", "variableCollectionId": "VC:1",
                        "valuesByMode": {"M:1": 16, "M:2": 16}},
                "V:5": {"id": "V:5", "name": "copy/tagline", "resolvedType": "STRING", "variableCollectionId": "VC:1",
                        "valuesByMode": {"M:1": "Hello", "M:2": "Hello"}},
            }}}

    @staticmethod
    def _top_level(file: dict[str, Any], depth: int) -> set[str]:
        ids: set[str] = set()
        level = [file["document"]]
        for _ in range(depth + 1):
            ids.update(node["id"] for node in level)
            level = [child for node in level for child in node.get("children") or []]
        return ids

    @staticmethod
    def _listed(file: dict[str, Any], what: str, key: str) -> dict[str, Any]:
        if what == "styles":
            items = [{"key": entry["key"], "file_key": key, "node_id": node, "style_type": entry["styleType"],
                      "name": entry["name"], "description": ""} for node, entry in file["styles"].items()]
        else:
            items = [{"key": entry["key"], "file_key": key, "node_id": node, "name": entry["name"],
                      "description": ""} for node, entry in file["components"].items()]
        return {"status": 200, "error": False, "meta": {what: items}}

    # ------------------------------------------------------------------ HTTP
    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = urlsplit(str(request.url))
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        if url.hostname == EXPORT_HOST:
            node = url.path.strip("/").rsplit(".", 1)[0].replace("-", ":")
            if url.path.endswith(".svg"):
                return httpx.Response(200, content=logo_svg("#FFFFFF" if node == "20:2" else "#14213D"),
                                      headers={"content-type": "image/svg+xml"})
            return httpx.Response(200, content=png_bytes(540, 540), headers={"content-type": "image/png"})
        if not request.headers.get("x-figma-token", "").startswith("figma-token-for-"):
            return httpx.Response(403, json={"status": 403, "err": "Invalid token"})
        parts = url.path.split("/")                    # ['', 'v1', 'files', key, ...]
        if len(parts) >= 4 and parts[2] in ("files", "images"):
            key = parts[3]
            if key not in self.files:
                return httpx.Response(404, json={"status": 404, "err": "Not found"})
            if parts[2] == "images":
                ext = query.get("format", "png")
                return httpx.Response(200, json={"err": None, "images": {
                    node: f"https://{EXPORT_HOST}/{node.replace(':', '-')}.{ext}" for node in query["ids"].split(",")}})
            if len(parts) == 4:
                if "depth" not in query:
                    return httpx.Response(200, json=self.files[key])
                shown = self._top_level(self.files[key], int(query["depth"]))
                return httpx.Response(200, json={**self.files[key], "styles": {}, "components": {
                    node: entry for node, entry in self.files[key]["components"].items() if node in shown}})
            if parts[4] in ("styles", "components"):
                if self.library_forbidden:
                    return httpx.Response(403, json={"status": 403, "error": True, "message": "Forbidden"})
                return httpx.Response(200, json=self._listed(self.files[key], parts[4], key))
            if parts[4] == "nodes":
                return httpx.Response(200, json={"name": self.files[key]["name"], "nodes": {
                    node: ({"document": self.nodes[node]} if node in self.nodes else None)
                    for node in query["ids"].split(",")}})
            if parts[4:] == ["variables", "local"]:
                if self.variables_forbidden:
                    return httpx.Response(403, json={"status": 403, "error": True,
                                                     "message": "Limited by Figma plan"})
                return httpx.Response(200, json=self._variables())
        return httpx.Response(404, json={"status": 404, "err": "Not found"})


def install_apis(monkeypatch: pytest.MonkeyPatch, *fakes: Any) -> None:
    """Route the borrowed-connection providers' HTTP to the given fakes, by host."""
    routes: dict[str, Callable[[httpx.Request], httpx.Response]] = {
        host: fake.handler for fake in fakes for host in fake.hosts}

    def route(request: httpx.Request) -> httpx.Response:
        handler = routes.get(request.url.host)
        return handler(request) if handler else httpx.Response(599, text="no fake for this host")

    monkeypatch.setattr(http, "HTTP_FACTORY", lambda: httpx.AsyncClient(transport=httpx.MockTransport(route)))
