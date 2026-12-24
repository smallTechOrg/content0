"""Brand fonts and logos; SVG sanitising."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING

from sqlalchemy import select

from content0.config import get_settings
from content0.contracts.api import BrandFont, BrandLogo
from content0.contracts.brand import FontRef, LogoRef
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.errors import AppError, NotFound, ValidationFailed
from content0.fonts.catalog import FONT_MIMES, get_bundled, inspect_font
from content0.storage.files import file_refs
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

GROUNDS: tuple[str, ...] = ("light", "dark")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
MAX_SVG_ELEMENTS = 20_000
DEFAULT_SVG_SIZE = (300, 150)        # what a browser assumes for an SVG that states no size

_REMOVED_ELEMENTS = frozenset({
    "script", "foreignobject", "iframe", "object", "embed", "audio", "video", "handler", "listener", "meta",
    "link", "base",
})
_ANIMATION_ELEMENTS = frozenset({"set", "animate", "animatetransform", "animatemotion"})
_REFERENCE_ATTRIBUTES = frozenset({"href", "src", "action", "formaction", "data", "poster", "ping"})
_SAFE_DATA_URL = re.compile(r"^data:image/(png|jpeg|jpg|gif|webp);base64,[a-z0-9+/=\s]*$", re.I)
_CSS_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I | re.S)
_CSS_IMPORT = re.compile(r"@import\b[^;]*;?", re.I)
_CSS_ESCAPE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?")
_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_DANGEROUS = re.compile(r"(javascript|vbscript|livescript)\s*:|expression\s*\(|-moz-binding|behavior\s*:", re.I)
_LENGTH = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(px)?\s*$", re.I)


def unsupported(message: str, hint: str | None = None) -> AppError:
    return AppError("unsupported_file", message, hint, 415)


def check_size(data: bytes) -> None:
    """413 ``file_too_large`` above ``CONTENT0_MAX_UPLOAD_MB``; 422 for an empty upload."""
    settings = get_settings()
    if len(data) > settings.max_upload_bytes:
        raise AppError("file_too_large", f"The file is larger than {settings.max_upload_mb} MB.", None, 413)
    if not data:
        raise ValidationFailed("The file is empty.")


def brand_row(session: Session, brand_id: str) -> models.Brand:
    """The brand of this tenant that is not archived, or ``NotFound``."""
    brand = session.get(models.Brand, brand_id)
    if brand is None or brand.archived_at is not None:
        raise NotFound("This brand does not exist.")
    return brand


# --- views and references --------------------------------------------------------------------------------

def _font_order(row: models.BrandFont) -> tuple[str, str, int, int]:
    return row.family.casefold(), row.style, row.weight_min, row.weight_max


def font_views(ctx: TenantContext, rows: list[models.BrandFont]) -> list[BrandFont]:
    refs = file_refs(ctx, [row.file_id for row in rows if row.file_id])
    return [BrandFont(id=row.id, family=row.family, style=row.style, weight_min=row.weight_min,  # type: ignore[arg-type]
                      weight_max=row.weight_max, source=row.source,  # type: ignore[arg-type]
                      file=refs.get(row.file_id) if row.file_id else None)
            for row in sorted(rows, key=_font_order)]


def logo_views(ctx: TenantContext, rows: list[models.BrandLogo]) -> list[BrandLogo]:
    refs = file_refs(ctx, [row.file_id for row in rows])
    return [BrandLogo(ground=row.ground, format=row.format, width=row.width, height=row.height,  # type: ignore[arg-type]
                      file=refs[row.file_id])
            for row in sorted(rows, key=lambda item: GROUNDS.index(item.ground) if item.ground in GROUNDS else 9)
            if row.file_id in refs]


def font_refs_of(rows: list[models.BrandFont]) -> list[FontRef]:
    """What the renderer and the validator read. Every attached font has a stored file."""
    return [FontRef(id=row.id, family=row.family, weight_min=row.weight_min, weight_max=row.weight_max,
                    style=row.style, file_id=row.file_id, source=row.source)  # type: ignore[arg-type]
            for row in sorted(rows, key=_font_order) if row.file_id]


def logo_refs_of(rows: list[models.BrandLogo]) -> dict[str, LogoRef]:
    return {row.ground: LogoRef(ground=row.ground, file_id=row.file_id, format=row.format,  # type: ignore[arg-type]
                                width=row.width, height=row.height)
            for row in rows}


def list_fonts(ctx: TenantContext, brand_id: str) -> list[BrandFont]:
    with tenant_session(ctx) as session:
        rows = list(brand_row(session, brand_id).fonts)
        session.expunge_all()
    return font_views(ctx, rows)


# --- fonts -----------------------------------------------------------------------------------------------

def attach_bundled_font(ctx: TenantContext, brand_id: str, key: str) -> list[BrandFont]:
    """Attach every style of a bundled family (``fonts/catalog.py``) to the brand.

    The files are copied into the tenant's file store, so every font of a brand is read the same way.
    Styles the brand already has are left as they are."""
    family = get_bundled(key)
    if family is None:
        raise NotFound("This bundled font does not exist.")
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        have = {(row.style, row.weight_min, row.weight_max)
                for row in session.scalars(select(models.BrandFont).where(
                    models.BrandFont.brand_id == brand_id, models.BrandFont.family == family.family))}
    files = get_deps().files
    stored: list[tuple[str, str, int, int]] = []
    for file in family.files:
        if (file.style, file.weight_min, file.weight_max) in have:
            continue
        ext = file.file.rsplit(".", 1)[-1].lower()
        saved = files.put(ctx, kind="font", data=family.path(file).read_bytes(), ext=ext,
                          mime=FONT_MIMES.get(ext, "application/octet-stream"), brand_id=brand_id,
                          meta={"bundled_key": family.key, "original_name": file.file})
        stored.append((saved.id, file.style, file.weight_min, file.weight_max))
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        for file_id, style, weight_min, weight_max in stored:
            session.add(models.BrandFont(brand_id=brand_id, family=family.family, style=style,
                                         weight_min=weight_min, weight_max=weight_max, source="bundled",
                                         bundled_key=family.key, file_id=file_id))
        session.flush()
        rows = list(session.scalars(select(models.BrandFont).where(
            models.BrandFont.brand_id == brand_id, models.BrandFont.family == family.family)))
        session.expunge_all()
    return font_views(ctx, rows)


def upload_font(ctx: TenantContext, brand_id: str, name: str, data: bytes) -> BrandFont:
    """Family, style and weights are read from the file; 415 when it does not parse."""
    check_size(data)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in FONT_MIMES:
        raise unsupported("This font type is not supported. Use TTF, OTF or WOFF2.")
    try:
        info = inspect_font(data)
    except ValueError as exc:
        raise unsupported("This file could not be read as a font.", "Use a TTF, OTF or WOFF2 font file.") from exc
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
    files = get_deps().files
    saved = files.put(ctx, kind="font", data=data, ext=info.format, mime=FONT_MIMES[info.format],
                      brand_id=brand_id, meta={"original_name": name[:200]})
    replaced: list[str] = []
    try:
        with tenant_session(ctx) as session:
            brand_row(session, brand_id)
            for old in session.scalars(select(models.BrandFont).where(
                    models.BrandFont.brand_id == brand_id, models.BrandFont.family == info.family,
                    models.BrandFont.style == info.style, models.BrandFont.weight_min == info.weight_min,
                    models.BrandFont.weight_max == info.weight_max)):
                if old.file_id:
                    replaced.append(old.file_id)
                session.delete(old)
            session.flush()
            row = models.BrandFont(brand_id=brand_id, family=info.family, style=info.style,
                                   weight_min=info.weight_min, weight_max=info.weight_max, source="upload",
                                   file_id=saved.id)
            session.add(row)
            session.flush()
            session.expunge_all()
    except BaseException:
        files.delete(ctx, saved.id)
        raise
    _delete_files(ctx, replaced)
    return font_views(ctx, [row])[0]


def delete_font(ctx: TenantContext, brand_id: str, font_id: str) -> None:
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        row = session.get(models.BrandFont, font_id)
        if row is None or row.brand_id != brand_id:
            raise NotFound("This font does not exist.")
        file_id = row.file_id
        session.delete(row)
    _delete_files(ctx, [file_id] if file_id else [])


def _delete_files(ctx: TenantContext, file_ids: list[str]) -> None:
    files = get_deps().files
    for file_id in file_ids:
        try:
            files.delete(ctx, file_id)
        except NotFound:
            continue


# --- logos -----------------------------------------------------------------------------------------------

def check_ground(ground: str) -> str:
    if ground not in GROUNDS:
        raise ValidationFailed("The ground of a logo is 'light' or 'dark'.")
    return ground


def upload_logo(ctx: TenantContext, brand_id: str, ground: str, name: str, data: bytes) -> BrandLogo:
    """SVG (sanitised) or PNG; replaces the logo for that ground."""
    check_ground(ground)
    check_size(data)
    if data.startswith(PNG_MAGIC):
        fmt, mime = "png", "image/png"
        width, height = _png_size(data)
    else:
        try:
            data = sanitize_svg(data)
            width, height = svg_size(data)
        except ValueError as exc:
            raise unsupported("This file could not be read as a logo.", "Use an SVG or a PNG file.") from exc
        fmt, mime = "svg", "image/svg+xml"
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
    files = get_deps().files
    saved = files.put(ctx, kind="logo", data=data, ext=fmt, mime=mime, brand_id=brand_id,
                      meta={"width": width, "height": height, "original_name": name[:200], "ground": ground})
    replaced: list[str] = []
    try:
        with tenant_session(ctx) as session:
            brand_row(session, brand_id)
            for old in session.scalars(select(models.BrandLogo).where(
                    models.BrandLogo.brand_id == brand_id, models.BrandLogo.ground == ground)):
                replaced.append(old.file_id)
                session.delete(old)
            session.flush()
            row = models.BrandLogo(brand_id=brand_id, ground=ground, file_id=saved.id, format=fmt, width=width,
                                   height=height)
            session.add(row)
            session.flush()
            session.expunge_all()
    except BaseException:
        files.delete(ctx, saved.id)
        raise
    _delete_files(ctx, replaced)
    return logo_views(ctx, [row])[0]


def delete_logo(ctx: TenantContext, brand_id: str, ground: str) -> None:
    check_ground(ground)
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        row = session.scalar(select(models.BrandLogo).where(
            models.BrandLogo.brand_id == brand_id, models.BrandLogo.ground == ground))
        if row is None:
            raise NotFound("This brand has no logo for that ground.")
        file_id = row.file_id
        session.delete(row)
    _delete_files(ctx, [file_id])


def _png_size(data: bytes) -> tuple[int, int]:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG" or image.width < 1 or image.height < 1:
                raise ValueError("not a PNG")
            return image.width, image.height
    except Exception as exc:  # Pillow raises many error types on corrupt input
        raise unsupported("This PNG could not be read.", "Use an SVG or a PNG file.") from exc


# --- SVG -------------------------------------------------------------------------------------------------

def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1].lower()


def _flat(value: str) -> str:
    """The value as a browser would read it: CSS escapes resolved, whitespace and control characters gone."""
    def unescape(match: re.Match[str]) -> str:
        try:
            return chr(int(match.group(1), 16))
        except (ValueError, OverflowError):
            return ""

    value = _CSS_ESCAPE.sub(unescape, value)
    return re.sub(r"[\s\x00-\x20\\]+", "", value)


def _safe_reference(value: str) -> bool:
    """Only references inside the same document (``#id``) and embedded raster images are kept."""
    flat = _flat(value)
    return flat.startswith("#") or bool(_SAFE_DATA_URL.match(value.strip()))


def _clean_css(css: str) -> str:
    css = _CSS_COMMENT.sub(" ", css)
    css = _CSS_IMPORT.sub(" ", css)

    def keep_url(match: re.Match[str]) -> str:
        return match.group(0) if _flat(match.group(2)).startswith("#") else "none"

    css = _CSS_URL.sub(keep_url, css)
    if _DANGEROUS.search(_flat(css)) or "@import" in _flat(css).lower():
        return ""
    return css


def _clean_element(element: ET.Element) -> None:
    for name in list(element.attrib):
        local = _local(name)
        value = element.attrib[name]
        if local.startswith("on"):
            del element.attrib[name]
        elif local in _REFERENCE_ATTRIBUTES:
            if not _safe_reference(value):
                del element.attrib[name]
        elif local == "style":
            cleaned = _clean_css(value)
            if cleaned.strip():
                element.attrib[name] = cleaned
            else:
                del element.attrib[name]
        elif _DANGEROUS.search(_flat(value)):
            del element.attrib[name]
        elif "url(" in _flat(value).lower():
            if not all(_flat(found[1]).startswith("#") for found in _CSS_URL.findall(value)):
                del element.attrib[name]
    if _local(element.tag) == "style":
        element.text = _clean_css(element.text or "")
        for child in list(element):
            element.remove(child)


def _strip(parent: ET.Element) -> None:
    for child in list(parent):
        if not isinstance(child.tag, str):           # comments and processing instructions
            parent.remove(child)
            continue
        local = _local(child.tag)
        animated = _local(child.attrib.get("attributeName", ""))
        if local in _REMOVED_ELEMENTS or (
                local in _ANIMATION_ELEMENTS and (animated in _REFERENCE_ATTRIBUTES or animated.startswith("on"))):
            tail = child.tail
            parent.remove(child)
            if tail and tail.strip():
                parent.text = (parent.text or "") + tail
            continue
        _clean_element(child)
        _strip(child)


def _parse_svg(data: bytes) -> ET.Element:
    head = data[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if not head.startswith(b"<"):
        raise ValueError("not an SVG document")
    if re.search(rb"<!ENTITY", data, re.I):
        raise ValueError("SVG files with entity declarations are not accepted")
    data = re.sub(rb"<!DOCTYPE[^>\[]*(\[[^\]]*\])?\s*>", b"", data, count=1, flags=re.I)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("the SVG is not well-formed XML") from exc
    if _local(root.tag) != "svg" or (root.tag.startswith("{") and not root.tag.startswith("{" + SVG_NS + "}")):
        raise ValueError("the root element is not <svg>")
    return root


def sanitize_svg(data: bytes) -> bytes:
    """Remove ``script``, ``foreignObject``, event attributes, external references and ``javascript:`` URLs.

    Raises ``ValueError`` when the bytes are not a well-formed SVG document."""
    root = _parse_svg(data)
    if sum(1 for _ in root.iter()) > MAX_SVG_ELEMENTS:
        raise ValueError("the SVG is too complex")
    _clean_element(root)
    _strip(root)
    if not root.tag.startswith("{"):                 # an SVG without the namespace would not render in <img>
        for element in root.iter():
            if isinstance(element.tag, str) and not element.tag.startswith("{"):
                element.tag = "{" + SVG_NS + "}" + element.tag
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def svg_size(data: bytes) -> tuple[int, int]:
    """Intrinsic size: ``width``/``height`` in px, else the ``viewBox``, else the browser default."""
    root = _parse_svg(data)
    width = _LENGTH.match(root.attrib.get("width", ""))
    height = _LENGTH.match(root.attrib.get("height", ""))
    box = re.split(r"[\s,]+", root.attrib.get("viewBox", "").strip())
    box_size: tuple[float, float] | None = None
    if len(box) == 4:
        try:
            box_size = (float(box[2]), float(box[3]))
        except ValueError:
            box_size = None
    if box_size is not None and (box_size[0] <= 0 or box_size[1] <= 0):
        box_size = None
    if width and height:
        size = (float(width.group(1)), float(height.group(1)))
    elif box_size is not None:
        if width:
            size = (float(width.group(1)), float(width.group(1)) * box_size[1] / box_size[0])
        elif height:
            size = (float(height.group(1)) * box_size[0] / box_size[1], float(height.group(1)))
        else:
            size = box_size
    else:
        size = (float(DEFAULT_SVG_SIZE[0]), float(DEFAULT_SVG_SIZE[1]))
    if size[0] <= 0 or size[1] <= 0:
        raise ValueError("the SVG has no size")
    return max(1, round(size[0])), max(1, round(size[1]))
