from __future__ import annotations

import hashlib

import pytest

from content0.fonts.catalog import (
    BUNDLED_DIR,
    bundled_catalog,
    bundled_families,
    find_bundled_family,
    get_bundled,
    inspect_font,
)

EXPECTED_KEYS = {"montserrat", "inter", "poppins", "source-sans-3", "lora", "playfair-display"}


def test_the_six_families_are_bundled_each_with_its_licence() -> None:
    catalog = bundled_catalog()
    assert {family.key for family in catalog} == EXPECTED_KEYS
    assert len(bundled_families()) == 6
    for family in catalog:
        licence = (BUNDLED_DIR / family.directory / family.licence_file).read_text(encoding="utf-8")
        assert "SIL OPEN FONT LICENSE Version 1.1" in licence
        assert family.licence == "OFL-1.1"
        assert family.styles == ["normal", "italic"]


def test_every_bundled_file_is_a_real_font_that_matches_the_manifest() -> None:
    for family in bundled_catalog():
        assert family.files
        for file in family.files:
            data = family.path(file).read_bytes()
            assert hashlib.sha256(data).hexdigest() == file.sha256
            info = inspect_font(data)                      # raises if the bytes are not a font
            assert info.family == family.family
            assert (info.style, info.weight_min, info.weight_max) == (file.style, file.weight_min, file.weight_max)


def test_a_bundled_family_can_be_found_by_key_and_by_name_and_covers_weights() -> None:
    first = bundled_catalog()[0]
    assert get_bundled(first.key) == first
    assert find_bundled_family(first.family.upper()) == first
    assert get_bundled("comic-sans") is None and find_bundled_family("Comic Sans") is None
    assert first.weight_min <= 400 <= first.weight_max
    assert first.file_for(800, "normal") is not None
    assert first.file_for(800, "italic") is not None


@pytest.mark.parametrize("data", [b"", b"<html><body>404 Not Found</body></html>", b"\x00\x01\x00\x00garbage"])
def test_bytes_that_are_not_a_font_are_refused(data: bytes) -> None:
    with pytest.raises(ValueError):
        inspect_font(data)
