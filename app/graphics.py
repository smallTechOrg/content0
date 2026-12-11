"""Branded social graphics, rendered locally with Pillow (no image model, no cost).

Templates: announcement · quote · stat · tips
Sizes:     square 1080x1080 · portrait 1080x1350 · landscape 1200x675
Styles:    bold (brand color) · light · dark · gradient
"""
import io
import os
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent

SIZES = {
    "square": (1080, 1080),
    "portrait": (1080, 1350),
    "landscape": (1200, 675),
}
DEFAULT_SIZE = {"linkedin": "square", "x": "landscape", "x_thread": "landscape", "instagram": "portrait"}
STYLES = ["bold", "light", "dark", "gradient"]

TEMPLATES = {
    "announcement": {
        "label": "Announcement",
        "fields": {"eyebrow": 18, "headline": 70, "subline": 110, "cta": 24},
        "guide": "news, launches, features, events. eyebrow is a 1-3 word tag like 'NEW' or 'Now live'; cta is a 2-4 word action.",
    },
    "quote": {
        "label": "Quote",
        "fields": {"quote": 150, "attribution": 40},
        "guide": "a strong opinion, insight or memorable line from the post. attribution is the brand or a person named in the facts.",
    },
    "stat": {
        "label": "Stat",
        "fields": {"stat": 10, "label": 45, "context": 110},
        "guide": "ONLY when the post or facts contain a real number (price, time, percentage, count). stat is just the figure, e.g. '5 min' or '$12'.",
    },
    "tips": {
        "label": "Tips / list",
        "fields": {"title": 55, "points": 50},  # points: list of 2-4 strings, each ≤50
        "guide": "how-tos, steps, reasons, checklists. 2-4 short points.",
    },
}

SAMPLE_FIELDS = {
    "announcement": {"eyebrow": "New", "headline": "Your headline goes here in a few bold words",
                     "subline": "A supporting line that explains the news in one sentence.", "cta": "Learn more"},
    "quote": {"quote": "The best content sounds like the people who made it, not like a template.", "attribution": "Our team"},
    "stat": {"stat": "5 min", "label": "to set up", "context": "A short line of context that makes the number meaningful."},
    "tips": {"title": "Three things to try this week", "points": ["Lead with the problem", "Show, don't tell", "End with one clear ask"]},
}

DEFAULT_IDENTITY = {"color_primary": "#4F46E5", "color_accent": "#F59E0B", "color_dark": "#111827",
                    "color_light": "#F8FAFC", "font_family": "Avenir Next", "graphic_style": "bold", "footer_text": ""}

# ---------------------------------------------------------------- fonts
FONT_CANDIDATES = {
    # family: list of (path, regular_style_names, bold_style_names)
    "Avenir Next": [("/System/Library/Fonts/Avenir Next.ttc", ["Medium", "Regular"], ["Bold", "Demi Bold"])],
    "Helvetica Neue": [("/System/Library/Fonts/HelveticaNeue.ttc", ["Regular"], ["Bold"])],
    "Futura": [("/System/Library/Fonts/Supplemental/Futura.ttc", ["Medium"], ["Bold"])],
    "Gill Sans": [("/System/Library/Fonts/Supplemental/GillSans.ttc", ["Regular"], ["SemiBold", "Bold"])],
    "Georgia": [("/System/Library/Fonts/Supplemental/Georgia.ttf", None, None),
                ("/System/Library/Fonts/Supplemental/Georgia Bold.ttf", None, None)],
    "Baskerville": [("/System/Library/Fonts/Supplemental/Baskerville.ttc", ["Regular"], ["SemiBold", "Bold"])],
    "Verdana": [("/System/Library/Fonts/Supplemental/Verdana.ttf", None, None),
                ("/System/Library/Fonts/Supplemental/Verdana Bold.ttf", None, None)],
    "Trebuchet MS": [("/System/Library/Fonts/Supplemental/Trebuchet MS.ttf", None, None),
                     ("/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf", None, None)],
    "Arial": [("/System/Library/Fonts/Supplemental/Arial.ttf", None, None),
              ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", None, None)],
    "DejaVu Sans": [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", None, None),
                    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", None, None)],
}


def _find_index(path: str, names: list[str]) -> int | None:
    for want in names:
        for i in range(24):
            try:
                if ImageFont.truetype(path, 10, index=i).getname()[1] == want:
                    return i
            except OSError:
                break
    return None


@lru_cache(maxsize=None)
def _resolve_family(family: str):
    """Returns ((regular_path, idx), (bold_path, idx)) or None if not installed."""
    cands = FONT_CANDIDATES.get(family)
    if not cands:
        return None
    if len(cands) == 2 and cands[0][1] is None:  # separate regular + bold files
        if all(os.path.exists(c[0]) for c in cands):
            return (cands[0][0], 0), (cands[1][0], 0)
        return None
    path, reg, bold = cands[0]
    if not os.path.exists(path):
        return None
    ri, bi = _find_index(path, reg), _find_index(path, bold)
    if ri is None or bi is None:
        return None
    return (path, ri), (path, bi)


def available_fonts() -> list[str]:
    return [f for f in FONT_CANDIDATES if _resolve_family(f)]


class Fonts:
    def __init__(self, family: str, custom_path: str | None = None):
        if custom_path and os.path.exists(custom_path):
            self.regular = self.bold = (custom_path, 0)
        else:
            res = _resolve_family(family) or next((_resolve_family(f) for f in available_fonts()), None)
            self.regular, self.bold = res if res else (None, None)

    def get(self, size: int, bold: bool = False):
        spec = self.bold if bold else self.regular
        if spec is None:
            return ImageFont.load_default(size)
        return _font(spec[0], spec[1], size)


@lru_cache(maxsize=512)
def _font(path, index, size):
    return ImageFont.truetype(path, size, index=index)


# ---------------------------------------------------------------- colors
def hex_to_rgb(h: str, fallback=(79, 70, 229)) -> tuple[int, int, int]:
    h = (h or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        return fallback
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable_on(bg, *candidates):
    """Best-contrast candidate for text on bg (falls back to black/white)."""
    options = list(candidates) + [(255, 255, 255), (17, 17, 17)]
    best = max(options, key=lambda c: contrast(c, bg))
    for c in candidates:  # prefer brand colors when they're readable enough
        if contrast(c, bg) >= 4.5:
            return c
    return best


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ---------------------------------------------------------------- text layout
def wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit(draw, text, fonts, bold, max_w, max_h, start, minimum, spacing=1.18, max_lines=None):
    """Largest font size where wrapped text fits the box. Returns (font, lines, line_h)."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    size = start
    while True:
        font = fonts.get(size, bold)
        lines = wrap(draw, text, font, max_w)
        line_h = round(size * spacing)
        too_wide = any(draw.textlength(ln, font=font) > max_w for ln in lines)
        if (len(lines) * line_h <= max_h and not too_wide and (not max_lines or len(lines) <= max_lines)) or size <= minimum:
            break
        size = max(minimum, int(size * 0.92))
    if max_lines and len(lines) > max_lines:  # still too long at minimum size: truncate with ellipsis
        lines = lines[:max_lines]
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > max_w:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip() + "…"
    return font, lines, line_h


def draw_lines(draw, x, y, lines, font, line_h, fill, align="left", box_w=0):
    for i, ln in enumerate(lines):
        lx = x
        if align == "center":
            lx = x + (box_w - draw.textlength(ln, font=font)) / 2
        draw.text((lx, y + i * line_h), ln, font=font, fill=fill)
    return y + len(lines) * line_h


# ---------------------------------------------------------------- rendering
class Theme:
    def __init__(self, identity: dict, style: str):
        idn = {**DEFAULT_IDENTITY, **{k: v for k, v in identity.items() if v}}
        self.primary = hex_to_rgb(idn["color_primary"])
        self.accent = hex_to_rgb(idn["color_accent"], (245, 158, 11))
        self.dark = hex_to_rgb(idn["color_dark"], (17, 24, 39))
        self.light = hex_to_rgb(idn["color_light"], (248, 250, 252))
        self.style = style if style in STYLES else "bold"
        if self.style == "light":
            self.bg, self.bg2 = self.light, self.light
        elif self.style == "dark":
            self.bg, self.bg2 = self.dark, self.dark
        elif self.style == "gradient":
            self.bg, self.bg2 = self.primary, mix(self.primary, self.dark, 0.55)
        else:
            self.bg, self.bg2 = self.primary, self.primary
        mid = mix(self.bg, self.bg2, 0.5)
        self.text = readable_on(mid, self.dark, self.light)
        self.muted = mix(self.text, mid, 0.35)
        # highlight color: accent if it reads on this background, else primary, else text
        self.highlight = next((c for c in (self.accent, self.primary) if contrast(c, mid) >= 3.0), self.text)
        self.on_highlight = readable_on(self.highlight, self.dark, self.light)
        self.decor = mix(mid, self.highlight, 0.18)


def _background(img, theme):
    w, h = img.size
    d = ImageDraw.Draw(img)
    if theme.bg != theme.bg2:
        for y in range(h):  # diagonal-ish gradient via vertical + horizontal blend
            d.line([(0, y), (w, y)], fill=mix(theme.bg, theme.bg2, y / h))
        overlay = Image.new("RGB", (w, h), theme.bg2)
        mask = Image.linear_gradient("L").rotate(90).resize((w, h))  # adds a left→right component
        img.paste(overlay, (0, 0), mask.point(lambda v: int(v * 0.35)))
    else:
        d.rectangle([0, 0, w, h], fill=theme.bg)
    # decorative circles
    u = min(w, h)
    d.ellipse([w - u * 0.42, -u * 0.22, w + u * 0.22, u * 0.42], fill=theme.decor)
    # small accent dot tucked into the top-right corner, clear of the text area
    r = u * 0.028
    d.ellipse([w - u * 0.075 - r, u * 0.075 - r, w - u * 0.075 + r, u * 0.075 + r], fill=theme.highlight)
    if theme.style == "light":
        d.rectangle([0, 0, round(u * 0.022), h], fill=theme.primary)


def _footer(img, theme, fonts, identity, brand_name, logo_path, pad):
    w, h = img.size
    d = ImageDraw.Draw(img)
    u = min(w, h)
    fh = round(u * 0.055)
    y = h - pad - fh
    x = pad
    logo_drawn = False
    if logo_path and os.path.exists(logo_path):
        try:
            logo = Image.open(logo_path).convert("RGBA")
            scale = fh / logo.height
            logo = logo.resize((max(1, round(logo.width * scale)), fh), Image.LANCZOS)
            if logo.width > u * 0.4:
                scale = (u * 0.4) / logo.width
                logo = logo.resize((round(logo.width * scale), max(1, round(logo.height * scale))), Image.LANCZOS)
            img.paste(logo, (x, y + (fh - logo.height) // 2), logo)
            logo_drawn = True
        except OSError:
            pass
    if not logo_drawn and brand_name:
        f = fonts.get(round(fh * 0.62), True)
        d.text((x, y + fh * 0.18), brand_name, font=f, fill=theme.text)
    footer = (identity.get("footer_text") or "").strip()
    if footer:
        f = fonts.get(round(fh * 0.5), False)
        tw = d.textlength(footer, font=f)
        d.text((w - pad - tw, y + fh * 0.25), footer, font=f, fill=theme.muted)
    return y


def _pill(d, x, y, text, font, bg, fg, padx, pady, arrow=False):
    tw = d.textlength(text, font=font)
    asc, desc = font.getmetrics()
    hgt = asc + desc + pady * 2
    aw = round(asc * 0.9) if arrow else 0
    gap = round(padx * 0.6) if arrow else 0
    d.rounded_rectangle([x, y, x + tw + gap + aw + padx * 2, y + hgt], radius=hgt // 2, fill=bg)
    d.text((x + padx, y + pady), text, font=font, fill=fg)
    if arrow:  # drawn, so it works in fonts without an arrow glyph
        ax, cy = x + padx + tw + gap, y + hgt / 2
        lw = max(2, round(asc * 0.11))
        d.line([(ax, cy), (ax + aw, cy)], fill=fg, width=lw)
        d.line([(ax + aw * 0.55, cy - aw * 0.42), (ax + aw, cy), (ax + aw * 0.55, cy + aw * 0.42)], fill=fg, width=lw, joint="curve")
    return y + hgt


def render(template: str, fields: dict, size: str = "square", style: str = "bold", identity: dict | None = None,
           brand_name: str = "", logo_path: str | None = None, custom_font: str | None = None) -> bytes:
    identity = identity or {}
    template = template if template in TEMPLATES else "announcement"
    w, h = SIZES.get(size, SIZES["square"])
    theme = Theme(identity, style or identity.get("graphic_style") or "bold")
    fonts = Fonts(identity.get("font_family") or DEFAULT_IDENTITY["font_family"], custom_font)
    img = Image.new("RGB", (w, h), theme.bg)
    _background(img, theme)
    d = ImageDraw.Draw(img)
    u = min(w, h) if w <= h * 1.3 else round(min(w, h) * 1.2)  # landscape: scale type up a little
    pad = round(min(w, h) * 0.08)
    footer_top = _footer(img, theme, fonts, identity, brand_name, logo_path, pad)
    top, bottom = pad, footer_top - round(u * 0.05)
    if h > w and template != "announcement":  # portrait: sit the content lower so it isn't top-heavy
        top += round((h - w) * 0.45)
    box_w = w - pad * 2 - (round(u * 0.06) if w > h else 0)
    landscape = w > h * 1.3
    f = clean_fields(template, fields)

    if template == "announcement":
        y = top
        if f.get("eyebrow"):
            ef = fonts.get(round(u * 0.034), True)
            y = _pill(d, pad, y, f["eyebrow"].upper(), ef, theme.highlight, theme.on_highlight, round(u * 0.025), round(u * 0.012))
            y += round(u * 0.05)
        cta_h = round(u * 0.10) if f.get("cta") else 0
        sub_room = round((bottom - y - cta_h) * ((0.40 if landscape else 0.30) if f.get("subline") else 0))
        hf, hl, hlh = fit(d, f.get("headline", ""), fonts, True, box_w, bottom - y - sub_room - cta_h,
                          round(u * (0.105 if not landscape else 0.09)), round(u * 0.045), 1.1, max_lines=3 if landscape else 5)
        y = draw_lines(d, pad, y, hl, hf, hlh, theme.text) + round(u * 0.03)
        if f.get("subline"):
            sf, sl, slh = fit(d, f["subline"], fonts, False, box_w * 0.92, bottom - y - cta_h,
                              round(u * 0.042), round(u * 0.032), 1.3, max_lines=3 if landscape else 4)
            y = draw_lines(d, pad, y, sl, sf, slh, theme.muted) + round(u * 0.035)
        if f.get("cta"):
            cf = fonts.get(round(u * 0.034), True)
            _pill(d, pad, min(y, bottom - cta_h + round(u * 0.02)), f["cta"], cf, theme.highlight, theme.on_highlight,
                  round(u * 0.032), round(u * 0.016), arrow=True)

    elif template == "quote":
        serif = Fonts("Georgia") if _resolve_family("Georgia") else fonts
        qf = serif.get(round(u * 0.30), True)
        d.text((pad - round(u * 0.01), top - round(u * 0.09)), "\u201c", font=qf, fill=theme.highlight)
        y = top + round(u * 0.14)
        attr_h = round(u * 0.08) if f.get("attribution") else 0
        tf, tl, tlh = fit(d, f.get("quote", ""), fonts, True, box_w, bottom - y - attr_h,
                          round(u * 0.085), round(u * 0.04), 1.2, max_lines=7)
        y = draw_lines(d, pad, y, tl, tf, tlh, theme.text) + round(u * 0.035)
        if f.get("attribution"):
            af = fonts.get(round(u * 0.036), False)
            d.rectangle([pad, y + round(u * 0.022), pad + round(u * 0.05), y + round(u * 0.026)], fill=theme.highlight)
            d.text((pad + round(u * 0.07), y), f["attribution"], font=af, fill=theme.muted)

    elif template == "stat":
        y = top + round(u * (0.02 if landscape else 0.06))
        sf, sl, slh = fit(d, f.get("stat", ""), fonts, True, box_w, round(u * 0.34), round(u * 0.30), round(u * 0.10), 1.0, max_lines=1)
        y = draw_lines(d, pad, y, sl, sf, slh, theme.highlight) + round(u * 0.03)
        if f.get("label"):
            lf, ll, llh = fit(d, f["label"], fonts, True, box_w, round(u * 0.16), round(u * 0.07), round(u * 0.04), 1.12, max_lines=2)
            y = draw_lines(d, pad, y, ll, lf, llh, theme.text) + round(u * 0.03)
        if f.get("context"):
            cf, cl, clh = fit(d, f["context"], fonts, False, box_w * 0.9, bottom - y, round(u * 0.04), round(u * 0.026), 1.3, max_lines=4)
            draw_lines(d, pad, y, cl, cf, clh, theme.muted)

    elif template == "tips":
        points = f.get("points") or []
        if isinstance(points, str):
            points = [p.strip(" -•\t") for p in points.splitlines() if p.strip(" -•\t")]
        points = [str(p) for p in points][:4]
        y = top
        if landscape:  # two columns: title left, points right
            col_w = round(box_w * 0.40)
            tf, tl, tlh = fit(d, f.get("title", ""), fonts, True, col_w, bottom - top, round(u * 0.085), round(u * 0.045), 1.1, max_lines=5)
            draw_lines(d, pad, top + max(0, (bottom - top - len(tl) * tlh) / 2), tl, tf, tlh, theme.text)
            px = pad + col_w + round(u * 0.06)
            pw = w - px - pad
            if points:
                slot = (bottom - top) / len(points)
                num_d = round(min(u * 0.07, slot * 0.7))
                nf = fonts.get(round(num_d * 0.5), True)
                for i, p in enumerate(points):
                    py = top + i * slot
                    d.ellipse([px, py, px + num_d, py + num_d], fill=theme.highlight)
                    n = str(i + 1)
                    d.text((px + (num_d - d.textlength(n, font=nf)) / 2, py + num_d * 0.2), n, font=nf, fill=theme.on_highlight)
                    pf, pl, plh = fit(d, p, fonts, False, pw - num_d - round(u * 0.03), slot - round(u * 0.015),
                                      round(u * 0.046), round(u * 0.03), 1.2, max_lines=3)
                    draw_lines(d, px + num_d + round(u * 0.03), py + max(0, (num_d - len(pl) * plh) / 2), pl, pf, plh, theme.text)
            points = []  # done
        else:
            tf, tl, tlh = fit(d, f.get("title", ""), fonts, True, box_w, round((bottom - top) * 0.32),
                              round(u * 0.08), round(u * 0.045), 1.1, max_lines=3)
            y = draw_lines(d, pad, y, tl, tf, tlh, theme.text) + round(u * 0.045)
        if points:
            slot = min((bottom - y) / len(points), u * 0.17)
            num_d = round(min(u * 0.075, slot * 0.75))
            nf = fonts.get(round(num_d * 0.5), True)
            for i, p in enumerate(points):
                py = y + i * slot
                d.ellipse([pad, py, pad + num_d, py + num_d], fill=theme.highlight)
                n = str(i + 1)
                d.text((pad + (num_d - d.textlength(n, font=nf)) / 2, py + num_d * 0.2), n, font=nf, fill=theme.on_highlight)
                pf, pl, plh = fit(d, p, fonts, False, box_w - num_d - round(u * 0.035), slot - round(u * 0.02),
                                  round(u * 0.045), round(u * 0.026), 1.22, max_lines=3)
                text_h = len(pl) * plh
                draw_lines(d, pad + num_d + round(u * 0.035), py + max(0, (num_d - text_h) / 2), pl, pf, plh, theme.text)

    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def clean_fields(template: str, fields: dict) -> dict:
    """Keep only known fields for the template; normalise tips points to a list."""
    spec = TEMPLATES.get(template, TEMPLATES["announcement"])["fields"]
    out = {}
    for k in spec:
        v = (fields or {}).get(k)
        if k == "points":
            if isinstance(v, str):
                v = [p.strip(" -•\t") for p in v.splitlines() if p.strip(" -•\t")]
            out[k] = [str(p).strip() for p in (v or []) if str(p).strip()][:4]
        else:
            out[k] = str(v or "").strip()
    return out
