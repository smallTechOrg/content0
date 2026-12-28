"""A Figma file as a brand source (kind ``figma``), read with the token pasted on Connections (A232) or the tenant's
Figma token lent by Zer0 (identity.md C.6, ``figma:read``; sent in the header Zer0 names, ``X-Figma-Token`` for a
personal access token).

What is read, with Figma's REST API:

* colour styles (FILL) and text styles (TEXT): listed by ``GET /v1/files/<key>/styles`` (plus any the depth-2
  ``GET /v1/files/<key>`` names), their values from ``/nodes`` for the style nodes;
* local variables (COLOR and FLOAT, first mode of each collection); a 403 (the variables API is Enterprise only)
  is noted, not an error;
* logos: components (``GET /v1/files/<key>/components``, plus the depth-2 file's) or layers whose name contains
  "logo" or "wordmark", exported as SVG. A logo is attached as the
  brand's logo for its ground (guessed from its name, else from its own fills) only when the brand has none for
  that ground; an existing logo is never replaced;
* top-level frames (up to 12) as visual references: PNG at scale 0.5, stored as files, and the text of their text
  layers.

``SourceContent.text`` is a readable document that states every harvested value exactly as the harvest has it
("Colour style Gold Master: <its hex>"), so the extraction can quote it as the source (A19).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import anyio
import httpx
from sqlalchemy import select

from content0.brands import textio
from content0.clock import utc_now
from content0.db import models
from content0.db.session import tenant_session
from content0.errors import AppError, NotFound
from content0.logging import get_logger
from content0.providers.base import (
    BorrowedToken,
    ConnectionProvider,
    ConnectionState,
    SourceContent,
    SourceError,
    SourceRef,
)
from content0.providers.zer0 import http
from content0.storage.files import FileStore
from content0.tenancy.context import TenantContext

log = get_logger(__name__)

API = "https://api.figma.com/v1"
MAX_FRAMES = 12
MAX_LOGOS = 6
MAX_STYLES = 200
MAX_VARIABLES = 200
MAX_LAYER_CHARS = 4000            # text of one frame's text layers
IDS_PER_CALL = 50
_KEY = re.compile(r"^[A-Za-z0-9]{10,64}$")
_KINDS = ("file", "design", "board", "proto", "slides", "deck")
_LOGO_WORDS = ("logo", "wordmark", "logotype", "brandmark")
_DARK_GROUND_WORDS = ("reversed", "reverse", "white", "negative", "inverse", "inverted", "knockout", "on dark",
                      "dark")
_LIGHT_GROUND_WORDS = ("on light", "positive", "black", "light")
_FRAME_TYPES = frozenset({"FRAME", "COMPONENT", "COMPONENT_SET", "INSTANCE", "SECTION"})
_CASES = {"UPPER": ("upper case", "upper"), "TITLE": ("title case", "title"), "LOWER": ("lower case", "as_given"),
          "SMALL_CAPS": ("small capitals", "as_given"), "SMALL_CAPS_FORCED": ("small capitals", "as_given")}


def figma_link(link: str) -> tuple[str, str | None]:
    """The file key (a branch key when the link names a branch) and the node id ("1:2") of a Figma link."""
    text = (link or "").strip()
    parts = urlsplit(text if "://" in text else f"https://{text}")     # browsers hide it, so it is often missing
    host = (parts.hostname or "").lower()
    segments = [segment for segment in parts.path.split("/") if segment]
    if host in ("figma.com", "www.figma.com") and len(segments) >= 2 and segments[0] in _KINDS \
            and _KEY.match(segments[1]):
        key = segments[1]
        if len(segments) >= 4 and segments[2] == "branch" and _KEY.match(segments[3]):
            key = segments[3]
        node = parse_qs(parts.query).get("node-id", [""])[0].strip().replace("-", ":")
        return key, (node if re.match(r"^[0-9A-Za-z;:]{3,64}$", node or "") else None)
    raise SourceError("fetch_failed", "This is not a Figma file link.",
                      hint="Copy the link from Figma's Share button (figma.com/design/…).")


def _number(value: float) -> str:
    return str(int(round(value))) if abs(value - round(value)) < 0.01 else f"{value:.1f}".rstrip("0").rstrip(".")


def hex_of(color: dict[str, Any]) -> str:
    def channel(name: str) -> int:
        return max(0, min(255, round(float(color.get(name) or 0) * 255)))
    return "#{:02X}{:02X}{:02X}".format(channel("r"), channel("g"), channel("b"))


def _luminance(hex_value: str) -> float:
    def linear(part: str) -> float:
        value = int(part, 16) / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    return 0.2126 * linear(hex_value[1:3]) + 0.7152 * linear(hex_value[3:5]) + 0.0722 * linear(hex_value[5:7])


def _solid(node: dict[str, Any]) -> tuple[str, float] | None:
    """The first visible solid fill of a node: (hex, opacity)."""
    for fill in node.get("fills") or []:
        if isinstance(fill, dict) and fill.get("type") == "SOLID" and fill.get("visible", True) is not False:
            color = fill.get("color") or {}
            opacity = float(fill.get("opacity", 1) if fill.get("opacity") is not None else 1)
            return hex_of(color), opacity * float(color.get("a", 1) if color.get("a") is not None else 1)
    return None


def _walk(node: dict[str, Any], limit: int = 5000) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    stack = [node]
    while stack and len(found) < limit:
        current = stack.pop()
        if not isinstance(current, dict) or current.get("visible") is False:
            continue
        found.append(current)
        stack.extend(reversed(current.get("children") or []))
    return found


def guess_ground(name: str, node: dict[str, Any] | None) -> tuple[str, str]:
    """(ground, why): the logo's name first ("reversed", "white", "dark" -> dark), else its own fills' luminance."""
    lower = name.lower().replace("_", " ").replace("-", " ")
    words = set(re.split(r"[\s/,.()]+", lower))
    for phrase in _DARK_GROUND_WORDS:
        if (phrase in words) or (" " in phrase and phrase in lower):
            return "dark", f'its name says "{phrase}"'
    for phrase in _LIGHT_GROUND_WORDS:
        if (phrase in words) or (" " in phrase and phrase in lower):
            return "light", f'its name says "{phrase}"'
    shades = [_luminance(hex_value) for item in _walk(node or {}, 400) if item.get("type") != "FRAME"
              for hex_value, _opacity in [_solid(item) or ("", 0.0)] if hex_value]
    if shades and sum(shades) / len(shades) > 0.6:
        return "dark", "its colours are light"
    return "light", "its colours are dark" if shades else "nothing said otherwise"


@dataclass
class FigmaRead:
    """Everything read from one file, before anything is stored."""

    key: str
    name: str
    node_id: str | None
    colors: list[dict[str, Any]] = field(default_factory=list)
    text_styles: list[dict[str, Any]] = field(default_factory=list)
    variables: list[dict[str, Any]] = field(default_factory=list)
    logos: list[dict[str, Any]] = field(default_factory=list)          # with "svg": bytes until stored
    frames: list[dict[str, Any]] = field(default_factory=list)         # with "png": bytes until stored
    notes: list[str] = field(default_factory=list)


def color_line(name: str, hex_value: str, *, variable: bool = False) -> str:
    return f"Colour {'variable' if variable else 'style'} {name}: {hex_value}"


def text_style_line(style: dict[str, Any]) -> str:
    parts = [f"{style['family']} {style['weight']}", f"{_number(style['size_px'])} px"]
    if style.get("line_height_text"):
        parts.append(f"line height {style['line_height_text']}")
    if style.get("letter_spacing_px"):
        parts.append(f"letter spacing {_number(style['letter_spacing_px'])} px")
    if style.get("case_text"):
        parts.append(style["case_text"])
    if style.get("style") == "italic":
        parts.append("italic")
    return f"Text style {style['name']}: {', '.join(parts)}"


def _text_style(name: str, node: dict[str, Any]) -> dict[str, Any] | None:
    style = node.get("style") or {}
    family = str(style.get("fontFamily") or "").strip()
    if not family:
        return None
    size = float(style.get("fontSize") or 16)
    unit = style.get("lineHeightUnit")
    line_text, line_ratio = None, None
    if unit == "FONT_SIZE_%" and style.get("lineHeightPercentFontSize"):
        percent = float(style["lineHeightPercentFontSize"])
        line_text, line_ratio = f"{_number(percent)}%", percent / 100
    elif unit == "PIXELS" and style.get("lineHeightPx"):
        line_text, line_ratio = f"{_number(float(style['lineHeightPx']))} px", float(style["lineHeightPx"]) / size
    case_text, case = _CASES.get(str(style.get("textCase") or ""), (None, "as_given"))
    italic = bool(style.get("italic")) or "italic" in str(style.get("fontPostScriptName") or "").lower()
    spacing = float(style.get("letterSpacing") or 0)
    return {"name": name, "family": family, "weight": int(style.get("fontWeight") or 400),
            "style": "italic" if italic else "normal", "size_px": size, "line_height_text": line_text,
            "line_height": round(line_ratio, 3) if line_ratio else None, "letter_spacing_px": spacing,
            "tracking_em": round(spacing / size, 3) if size else 0.0, "case_text": case_text, "case": case}


class _Api:
    def __init__(self, client: httpx.AsyncClient, token: BorrowedToken, base: str = API) -> None:
        self.client = client
        self.token = token
        self.base = base.rstrip("/")

    async def json(self, path: str, params: dict[str, str] | None = None, *,
                   quiet: tuple[int, ...] = ()) -> dict[str, Any] | int:
        """The JSON answer, or the status code when it is one of ``quiet``. Raises ``SourceError`` otherwise."""
        response = await http.get(self.client, f"{self.base}{path}", headers=self.token.headers(), params=params)
        if response.status_code in quiet:
            return response.status_code
        if response.status_code != 200:
            raise self.problem(response.status_code)
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("not an object")
        return data

    def problem(self, status: int) -> SourceError:
        who = f" ({self.token.account})" if self.token.account else ""
        if status in (401, 403):
            return SourceError("fetch_failed", f"The connected Figma account{who} cannot open this file.",
                               hint="Share the file with that Figma account (view access is enough), then read it "
                                    "again.")
        if status == 404:
            return SourceError("fetch_failed", "This Figma file does not exist, or the link is wrong.")
        if status == 429:
            return SourceError("connection_unavailable", "Figma is limiting requests. Try again in a minute.",
                               status=503)
        return SourceError("connection_unavailable", f"Figma answered with an error ({status}). Try again shortly.",
                           status=503)

    async def nodes(self, key: str, ids: list[str]) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), IDS_PER_CALL):
            batch = ids[start:start + IDS_PER_CALL]
            data = await self.json(f"/files/{key}/nodes", {"ids": ",".join(batch)})
            assert isinstance(data, dict)
            for node_id, entry in (data.get("nodes") or {}).items():
                if isinstance(entry, dict) and isinstance(entry.get("document"), dict):
                    found[node_id] = entry["document"]
        return found

    async def images(self, key: str, ids: list[str], fmt: str, scale: str | None = None) -> dict[str, bytes]:
        if not ids:
            return {}
        params = {"ids": ",".join(ids), "format": fmt}
        if scale:
            params["scale"] = scale
        data = await self.json(f"/images/{key}", params)
        assert isinstance(data, dict)
        found: dict[str, bytes] = {}
        for node_id, url in (data.get("images") or {}).items():
            if not isinstance(url, str) or not url.startswith("https://"):
                continue
            response = await http.get(self.client, url)        # a signed download link: no token sent
            if response.status_code == 200 and response.content:
                found[node_id] = response.content
        return found


async def read_file(client: httpx.AsyncClient, token: BorrowedToken, key: str, node_id: str | None,
                    base: str = API) -> FigmaRead:
    """Read styles, variables, logos and frames of one file (nothing stored)."""
    api = _Api(client, token, base)
    data = await api.json(f"/files/{key}", {"depth": "2"})
    assert isinstance(data, dict)
    read = FigmaRead(key=key, name=str(data.get("name") or "Figma file"), node_id=node_id)

    # The file at depth 2 names only the styles and components its first two levels use: the file's own lists
    # come from their endpoints, the depth-2 maps fill in what those leave out (styles that were never published).
    styles = await _listed(api, key, "styles", read)
    for node, entry in (data.get("styles") or {}).items():
        if isinstance(entry, dict):
            styles.setdefault(node, entry)
    style_ids = [node for node, entry in styles.items() if entry.get("styleType") in ("FILL", "TEXT")][:MAX_STYLES]
    components = await _listed(api, key, "components", read)
    for node, entry in {**(data.get("componentSets") or {}), **(data.get("components") or {})}.items():
        if isinstance(entry, dict):
            components.setdefault(node, entry)
    logo_ids = [node for node, entry in components.items() if isinstance(entry, dict)
                and any(word in str(entry.get("name") or "").lower() for word in _LOGO_WORDS)]
    pages = [page for page in (data.get("document") or {}).get("children") or [] if isinstance(page, dict)]
    frame_ids = [child["id"] for page in pages for child in page.get("children") or []
                 if isinstance(child, dict) and child.get("type") in _FRAME_TYPES and child.get("id")
                 and child.get("visible", True) is not False and child["id"] not in logo_ids][:MAX_FRAMES]
    if node_id:
        frame_ids = [node_id, *frame_ids]

    nodes = await api.nodes(key, list(dict.fromkeys([*style_ids, *logo_ids[:MAX_LOGOS * 2], *frame_ids])))

    seen_hex: set[str] = set()
    for node in style_ids:
        entry, document = styles[node], nodes.get(node)
        name = str(entry.get("name") or "").strip()
        if not name or document is None:
            continue
        if entry.get("styleType") == "FILL":
            solid = _solid(document)
            if solid is None:
                read.notes.append(f"Colour style {name} is not a solid colour and was left out.")
                continue
            hex_value, opacity = solid
            read.colors.append({"hex": hex_value, "count": 1, "where": "colour style", "name": name,
                                "opacity": round(opacity, 3), "quote": color_line(name, hex_value)})
            seen_hex.add(hex_value)
        else:
            text_style = _text_style(name, document)
            if text_style is not None:
                text_style["quote"] = text_style_line(text_style)
                read.text_styles.append(text_style)

    await _read_variables(api, key, read, seen_hex)

    named = nodes.get(node_id) if node_id else None
    if named is not None and named.get("type") in ("CANVAS", "SECTION", "GROUP"):
        frames = [child for child in named.get("children") or [] if isinstance(child, dict)
                  and child.get("type") in _FRAME_TYPES and child.get("id") not in logo_ids][:MAX_FRAMES]
    elif named is not None:                          # the link names one frame
        frames = [named]
    else:
        if node_id:
            read.notes.append("The node the link points at was not found; the file's frames were read instead.")
        frames = [nodes[frame] for frame in frame_ids if frame in nodes and frame != node_id]
    for frame in frames:
        layers = [str(item.get("characters") or "").strip() for item in _walk(frame)
                  if item.get("type") == "TEXT" and str(item.get("characters") or "").strip()]
        box = frame.get("absoluteBoundingBox") or {}
        read.frames.append({"node_id": str(frame.get("id")), "name": str(frame.get("name") or "Frame"),
                            "width": round(float(box.get("width") or 0)),
                            "height": round(float(box.get("height") or 0)),
                            "text": "\n".join(dict.fromkeys(layers))[:MAX_LAYER_CHARS]})

    logo_nodes = [nodes[node] for node in logo_ids if node in nodes]
    if not logo_nodes:                                # no logo component: layers named like one inside the frames
        logo_nodes = [item for frame in frames for item in _walk(frame, 2000)
                      if item is not frame and any(word in str(item.get("name") or "").lower() for word in _LOGO_WORDS)]
    picked: dict[str, dict[str, Any]] = {}
    for node in logo_nodes:
        name = str(node.get("name") or "Logo").strip()
        if name.lower() not in picked and len(picked) < MAX_LOGOS:
            picked[name.lower()] = node
    for node in picked.values():
        ground, why = guess_ground(str(node.get("name") or ""), node)
        read.logos.append({"node_id": str(node.get("id")), "name": str(node.get("name") or "Logo").strip(),
                           "ground": ground, "ground_reason": why})

    svgs = await api.images(key, [logo["node_id"] for logo in read.logos], "svg")
    for logo in read.logos:
        logo["svg"] = svgs.get(logo["node_id"])
    pngs = await api.images(key, [frame["node_id"] for frame in read.frames], "png", "0.5")
    for frame in read.frames:
        frame["png"] = pngs.get(frame["node_id"])
    return read


async def _listed(api: _Api, key: str, what: str, read: FigmaRead) -> dict[str, dict[str, Any]]:
    """``GET /v1/files/<key>/styles`` or ``/components``: ``{node_id: {"name", "styleType"}}`` in Figma's order.
    A refusal (403, 404) is a note: the depth-2 file still names some of them."""
    data = await api.json(f"/files/{key}/{what}", quiet=(400, 403, 404))
    if isinstance(data, int):
        label = "colour and text styles" if what == "styles" else "components (logos)"
        read.notes.append(f"Figma did not list the file's {label} ({data}); only those its pages show were read.")
        return {}
    found: dict[str, dict[str, Any]] = {}
    for entry in (data.get("meta") or {}).get(what) or []:
        if not isinstance(entry, dict) or not entry.get("node_id"):
            continue
        listed = {"name": str(entry.get("name") or ""), "key": entry.get("key")}
        if what == "styles":
            listed["styleType"] = entry.get("style_type")
        found.setdefault(str(entry["node_id"]), listed)
    return found


async def _read_variables(api: _Api, key: str, read: FigmaRead, seen_hex: set[str]) -> None:
    data = await api.json(f"/files/{key}/variables/local", quiet=(403, 404))
    if isinstance(data, int):
        read.notes.append("Variables were not read: Figma allows reading them only on Enterprise plans. The colour "
                          "and text styles were read." if data == 403 else "This file has no variables to read.")
        return
    meta = data.get("meta") or {}
    variables = {k: v for k, v in (meta.get("variables") or {}).items() if isinstance(v, dict)}
    collections = {k: v for k, v in (meta.get("variableCollections") or {}).items() if isinstance(v, dict)}

    def first_mode(collection_id: str) -> tuple[str | None, str]:
        collection = collections.get(collection_id) or {}
        modes = [mode for mode in collection.get("modes") or [] if isinstance(mode, dict)]
        chosen = collection.get("defaultModeId") or (modes[0].get("modeId") if modes else None)
        label = next((str(mode.get("name")) for mode in modes if mode.get("modeId") == chosen), "")
        return chosen, label

    def value_of(variable: dict[str, Any], depth: int = 0) -> Any:
        mode, _label = first_mode(str(variable.get("variableCollectionId") or ""))
        values = variable.get("valuesByMode") or {}
        value = values.get(mode) if mode in values else next(iter(values.values()), None)
        if isinstance(value, dict) and value.get("type") == "VARIABLE_ALIAS" and depth < 5:
            target = variables.get(str(value.get("id")))
            return value_of(target, depth + 1) if target else None
        return value

    for variable in list(variables.values())[:MAX_VARIABLES]:
        if variable.get("remote") is True or variable.get("hiddenFromPublishing") is True:
            continue
        kind, name = variable.get("resolvedType"), str(variable.get("name") or "").strip()
        if kind not in ("COLOR", "FLOAT") or not name:
            continue
        value = value_of(variable)
        collection_id = str(variable.get("variableCollectionId") or "")
        _mode, mode_label = first_mode(collection_id)
        entry: dict[str, Any] = {"name": name, "type": kind, "mode": mode_label,
                                 "collection": str((collections.get(collection_id) or {}).get("name") or "")}
        if kind == "COLOR" and isinstance(value, dict) and "r" in value:
            entry["value"] = hex_of(value)
            entry["quote"] = color_line(name, entry["value"], variable=True)
            if entry["value"] not in seen_hex:
                seen_hex.add(entry["value"])
                read.colors.append({"hex": entry["value"], "count": 1, "where": "colour variable", "name": name,
                                    "quote": entry["quote"]})
        elif kind == "FLOAT" and isinstance(value, int | float):
            entry["value"] = float(value)
            entry["quote"] = f"Number variable {name}: {_number(float(value))}"
        else:
            continue
        read.variables.append(entry)


def document_text(read: FigmaRead, locator: str | None) -> str:
    """The readable document the extraction quotes from."""
    lines = [f"Figma file: {read.name}"]
    if locator:
        lines.append(f"Link: {locator}")
    colours = [entry["quote"] for entry in read.colors]
    colours += [entry["quote"] for entry in read.variables if entry["type"] == "COLOR"]
    if colours:
        lines += ["", "Colour styles and colour variables", *dict.fromkeys(colours)]
    numbers = [entry["quote"] for entry in read.variables if entry["type"] == "FLOAT"]
    if numbers:
        lines += ["", "Number variables", *numbers]
    if read.text_styles:
        lines += ["", "Text styles", *(style["quote"] for style in read.text_styles)]
    if read.logos:
        lines += ["", "Logos", *(logo["line"] for logo in read.logos if logo.get("line"))]
    if read.frames:
        lines += ["", "Frames"]
        for frame in read.frames:
            size = f" ({frame['width']} × {frame['height']})" if frame["width"] and frame["height"] else ""
            lines += ["", f"Frame {frame['name']}{size}"]
            if frame["text"]:
                lines.append(frame["text"])
    if read.notes:
        lines += ["", "Notes", *read.notes]
    return "\n".join(lines).strip()[: textio.MAX_TEXT_CHARS]


def owned_file_ids(harvest: dict[str, Any] | None) -> set[str]:
    """Files a Figma harvest stored for itself (frames, logos not attached to the brand)."""
    harvest = harvest or {}
    if harvest.get("origin") != "figma":
        return set()
    owned = {str(frame["file_id"]) for frame in harvest.get("frames") or []
             if isinstance(frame, dict) and frame.get("file_id")}
    owned |= {str(logo["file_id"]) for logo in harvest.get("logos") or []
              if isinstance(logo, dict) and logo.get("file_id") and not logo.get("attached")}
    return owned


def _taken_grounds(ctx: TenantContext, brand_id: str) -> dict[str, str]:
    """The brand's logos: ground -> file id."""
    with tenant_session(ctx) as session:
        rows = session.execute(select(models.BrandLogo.ground, models.BrandLogo.file_id)
                               .where(models.BrandLogo.brand_id == brand_id)).all()
        return {ground: file_id for ground, file_id in rows}


class FigmaSources:
    """``ContextSourceProvider`` for ``figma``, with whichever Figma token the tenant has (A232)."""

    kinds: frozenset[str] = frozenset({"figma"})

    def __init__(self, connections: ConnectionProvider, files: FileStore, base: str = API) -> None:
        self.connections = connections
        self.files = files
        self.base = base

    def state(self, ctx: TenantContext) -> ConnectionState:
        return self.connections.state(ctx, "figma")

    async def fetch(self, ctx: TenantContext, source: SourceRef) -> SourceContent:
        key, node_id = figma_link(source.locator or "")
        token = await self.connections.access_token(ctx, "figma", ["figma:read"],  # type: ignore[call-arg]
                                                    on_behalf_of=source.on_behalf_of)
        try:
            async with http.client() as client:
                read = await read_file(client, token, key, node_id, self.base)
        except http.TooLarge as exc:
            raise SourceError("fetch_failed", "This Figma file is too large to read whole. Link one page or frame "
                                              "(copy the link with the frame selected).") from exc
        except (httpx.HTTPError, ValueError, AssertionError) as exc:
            log.warning("figma_fetch_failed", error=type(exc).__name__)
            raise SourceError("connection_unavailable", "Figma could not be reached. Try again shortly.",
                              status=503) from exc
        if not (read.colors or read.text_styles or read.variables or read.frames or read.logos):
            raise SourceError("fetch_failed", "Nothing usable was found in this Figma file: no colour or text "
                                              "styles, variables, logos or frames.")
        stored = await anyio.to_thread.run_sync(self._store, ctx, source, read)
        text = document_text(read, source.locator)
        title = source.title if source.title and source.title != source.locator else read.name
        log.info("figma_source_read", colors=len(read.colors), text_styles=len(read.text_styles),
                 variables=len(read.variables), logos=len(read.logos), frames=len(read.frames))
        return SourceContent(title=title[:300], text=text, harvest=self._harvest(read, stored), fetched_at=utc_now(),
                             content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest())

    def _store(self, ctx: TenantContext, source: SourceRef, read: FigmaRead) -> list[str]:
        """Store frames, attach logos to empty grounds; fill each logo's ``line``. Returns the new file ids."""
        from content0.brands import assets  # the brand services import the providers registry

        stored: list[str] = []
        brand_id = source.brand_id
        taken = _taken_grounds(ctx, brand_id) if brand_id else {}
        for logo in read.logos:
            svg = logo.pop("svg", None)
            head = f"Logo {logo['name']}: for {logo['ground']} backgrounds ({logo['ground_reason']})"
            if not svg:
                logo["line"] = f"{head}; Figma did not export it."
                continue
            if not brand_id:
                logo["line"] = f"{head}."
                continue
            if logo["ground"] not in taken:
                try:
                    view = assets.upload_logo(ctx, brand_id, logo["ground"], f"{logo['name'][:60]}.svg", svg)
                except (AppError, NotFound) as exc:
                    logo["line"] = f"{head}; it could not be used as a logo ({exc.message.rstrip('.')})."
                    continue
                taken[logo["ground"]] = view.file.id
                logo.update({"file_id": view.file.id, "attached": True})
                logo["line"] = f"{head}, attached as the brand's {logo['ground']}-ground logo."
                continue
            try:
                clean = assets.sanitize_svg(svg)
            except ValueError:
                logo["line"] = f"{head}; the exported SVG could not be read."
                continue
            if self._same_file(ctx, taken[logo["ground"]], clean):   # attached by an earlier reading
                logo.update({"file_id": taken[logo["ground"]], "attached": True})
                logo["line"] = f"{head}, attached as the brand's {logo['ground']}-ground logo."
                continue
            saved = self.files.put(ctx, kind="reference", data=clean, ext="svg", mime="image/svg+xml",
                                   brand_id=brand_id,
                                   meta={"origin": "figma", "role": "logo", "name": logo["name"][:200]})
            stored.append(saved.id)
            logo.update({"file_id": saved.id, "attached": False})
            logo["line"] = (f"{head}; kept as a reference, since the brand already has a {logo['ground']}-ground "
                            "logo.")
        for frame in read.frames:
            png = frame.pop("png", None)
            if not png or not brand_id or not png.startswith(b"\x89PNG"):
                continue
            saved = self.files.put(ctx, kind="reference", data=png, ext="png", mime="image/png", brand_id=brand_id,
                                   meta={"origin": "figma", "role": "frame", "name": frame["name"][:200]})
            stored.append(saved.id)
            frame["file_id"] = saved.id
        return stored

    def _same_file(self, ctx: TenantContext, file_id: str, data: bytes) -> bool:
        try:
            return self.files.info(ctx, file_id).sha256 == hashlib.sha256(data).hexdigest()
        except NotFound:
            return False

    @staticmethod
    def _harvest(read: FigmaRead, stored: list[str]) -> dict[str, Any]:
        families: dict[str, int] = {}
        for style in read.text_styles:
            families[style["family"]] = families.get(style["family"], 0) + 1
        return {
            "origin": "figma", "file_key": read.key, "file_name": read.name, "node_id": read.node_id,
            "colors": read.colors,
            "font_families": [{"family": family, "count": count} for family, count in families.items()],
            "text_styles": read.text_styles, "variables": read.variables,
            "logos": [{k: v for k, v in logo.items() if k != "line"} | {"note": logo.get("line", "")}
                      for logo in read.logos],
            "frames": [{k: v for k, v in frame.items() if k != "text"} for frame in read.frames],
            "notes": read.notes, "stored_files": stored,
        }
