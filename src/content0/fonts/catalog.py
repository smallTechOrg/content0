"""The bundled font catalogue (``bundled/manifest.json``) and font file inspection.

Family names live only in the manifest and the font files, never in code.
"""

from __future__ import annotations

import io
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

BUNDLED_DIR = Path(__file__).resolve().parent / "bundled"
MANIFEST = BUNDLED_DIR / "manifest.json"
FONT_MIMES: dict[str, str] = {"ttf": "font/ttf", "otf": "font/otf", "woff2": "font/woff2"}

FontStyle = Literal["normal", "italic"]


class FontInfo(BaseModel):
    """What a font file says about itself."""

    family: str                # name id 16, else 1
    style: FontStyle
    weight_min: int            # equal for a static font; the wght axis range for a variable font
    weight_max: int
    variable: bool
    format: Literal["ttf", "otf", "woff2"]


class BundledFile(BaseModel):
    file: str
    style: FontStyle
    weight_min: int
    weight_max: int
    sha256: str


class BundledFamily(BaseModel):
    key: str
    family: str
    directory: str
    licence: str               # e.g. "OFL-1.1"
    licence_file: str
    source: str                # where the files were downloaded from
    files: list[BundledFile]

    @property
    def styles(self) -> list[FontStyle]:
        return [style for style in ("normal", "italic") if any(f.style == style for f in self.files)]  # type: ignore[misc]

    @property
    def weight_min(self) -> int:
        return min(f.weight_min for f in self.files)

    @property
    def weight_max(self) -> int:
        return max(f.weight_max for f in self.files)

    def path(self, file: BundledFile) -> Path:
        return BUNDLED_DIR / self.directory / file.file

    def file_for(self, weight: int, style: str) -> BundledFile | None:
        """The file that covers a weight and style, if any."""
        for file in self.files:
            if file.style == style and file.weight_min <= weight <= file.weight_max:
                return file
        return None


def inspect_font(data: bytes) -> FontInfo:
    """Read family, style and weights from TTF, OTF or WOFF2 bytes. Raises ``ValueError`` when the bytes
    are not a font."""
    from fontTools.ttLib import TTFont, TTLibError

    try:
        font = TTFont(io.BytesIO(data), lazy=True, fontNumber=0)
        names = font["name"]
        family = names.getDebugName(16) or names.getDebugName(1)
        if not family:
            raise ValueError("the font has no family name")
        os2 = font["OS/2"] if "OS/2" in font else None
        italic = bool(
            (os2 is not None and os2.fsSelection & 0x01)
            or font["head"].macStyle & 0x02
            or ("post" in font and font["post"].italicAngle != 0)
        )
        weight_min = weight_max = int(os2.usWeightClass) if os2 is not None else 400
        variable = False
        if "fvar" in font:
            for axis in font["fvar"].axes:
                if axis.axisTag == "wght":
                    weight_min, weight_max, variable = int(axis.minValue), int(axis.maxValue), True
        flavor = font.flavor
        fmt = "woff2" if flavor == "woff2" else ("otf" if font.sfntVersion == "OTTO" else "ttf")
        if flavor == "woff":
            raise ValueError("WOFF 1 files are not supported: use TTF, OTF or WOFF2")
    except ValueError:
        raise
    except (TTLibError, KeyError, AttributeError, OSError, EOFError, AssertionError, ImportError) as exc:
        raise ValueError(f"not a readable font file ({type(exc).__name__})") from exc
    except Exception as exc:  # fontTools raises many low-level errors on corrupt input
        raise ValueError(f"not a readable font file ({type(exc).__name__})") from exc
    return FontInfo(family=str(family).strip(), style="italic" if italic else "normal",
                    weight_min=max(1, min(1000, weight_min)), weight_max=max(1, min(1000, weight_max)),
                    variable=variable, format=fmt)  # type: ignore[arg-type]


@lru_cache(maxsize=1)
def bundled_catalog() -> tuple[BundledFamily, ...]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return tuple(BundledFamily.model_validate(item) for item in data["families"])


def bundled_families() -> set[str]:
    """The family names that can be attached to a brand without an upload."""
    return {family.family for family in bundled_catalog()}


def get_bundled(key: str) -> BundledFamily | None:
    for family in bundled_catalog():
        if family.key == key:
            return family
    return None


def find_bundled_family(family_name: str) -> BundledFamily | None:
    """Look a bundled family up by its name (case-insensitive)."""
    wanted = family_name.strip().casefold()
    for family in bundled_catalog():
        if family.family.casefold() == wanted:
            return family
    return None
