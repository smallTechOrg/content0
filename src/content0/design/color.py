"""Hex parsing, WCAG contrast, ``readable_on`` and colour distance. No brand colour lives here."""

from __future__ import annotations

import re

BLACK = "#000000"
WHITE = "#FFFFFF"

_HEX6 = re.compile(r"^#?([0-9a-fA-F]{6})$")
_HEX3 = re.compile(r"^#?([0-9a-fA-F]{3})$")
_RGB = re.compile(r"^rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})(?:[\s,/]+([\d.]+%?))?\s*\)$")

RGB = tuple[int, int, int]


def parse_hex(value: str) -> RGB:
    """``#RRGGBB``, ``RRGGBB`` or ``#RGB`` -> (r, g, b). Raises ``ValueError`` otherwise."""
    text = value.strip()
    match = _HEX6.match(text)
    if match:
        digits = match.group(1)
    else:
        short = _HEX3.match(text)
        if not short:
            raise ValueError(f"not a hex colour: {value!r}")
        digits = "".join(ch * 2 for ch in short.group(1))
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def to_hex(rgb: RGB) -> str:
    """(r, g, b) -> ``#RRGGBB`` (upper case)."""
    r, g, b = (max(0, min(255, int(round(channel)))) for channel in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def normalize_hex(value: str) -> str:
    return to_hex(parse_hex(value))


def is_hex(value: str) -> bool:
    try:
        parse_hex(value)
    except ValueError:
        return False
    return True


def css_to_hex(value: str) -> str | None:
    """A computed CSS colour (``rgb(…)``, ``rgba(…)`` or hex) as ``#RRGGBB``; None when it is fully
    transparent or not a colour."""
    text = value.strip().lower()
    if not text or text == "transparent":
        return None
    match = _RGB.match(text)
    if match:
        alpha = match.group(4)
        if alpha is not None:
            amount = float(alpha.rstrip("%")) / (100 if alpha.endswith("%") else 1)
            if amount == 0:
                return None
        return to_hex((int(match.group(1)), int(match.group(2)), int(match.group(3))))
    return normalize_hex(text) if is_hex(text) else None


def _linear(channel: int) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(value: str) -> float:
    """WCAG 2 relative luminance, 0 (black) to 1 (white)."""
    r, g, b = parse_hex(value)
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def contrast_ratio(a: str, b: str) -> float:
    """WCAG 2 contrast ratio, 1 to 21."""
    la, lb = relative_luminance(a), relative_luminance(b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


def readable_on(ground: str, candidates: list[str] | tuple[str, ...] = (BLACK, WHITE)) -> str:
    """The candidate that contrasts most with ``ground`` (the first wins a tie)."""
    if not candidates:
        raise ValueError("no candidate colours")
    return max(candidates, key=lambda candidate: contrast_ratio(ground, candidate))


def color_distance(a: str, b: str) -> float:
    """Perceptual-ish distance between two colours, 0 (same) to about 765 (black to white): the
    "redmean" weighted RGB distance."""
    r1, g1, b1 = parse_hex(a)
    r2, g2, b2 = parse_hex(b)
    mean_r = (r1 + r2) / 2
    dr, dg, db = r1 - r2, g1 - g2, b1 - b2
    return (((512 + mean_r) * dr * dr) / 256 + 4 * dg * dg + ((767 - mean_r) * db * db) / 256) ** 0.5


def nearest(value: str, palette: list[str]) -> tuple[str, float] | None:
    """The palette colour closest to ``value`` and its distance; None for an empty palette."""
    if not palette:
        return None
    best = min(palette, key=lambda candidate: color_distance(value, candidate))
    return best, color_distance(value, best)


def same_color(a: str, b: str, tolerance: float = 0.0) -> bool:
    return color_distance(a, b) <= tolerance
