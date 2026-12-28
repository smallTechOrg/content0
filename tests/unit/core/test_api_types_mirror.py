"""``frontend/src/api/types.ts`` mirrors the contract models: same field names, same optional marks.

Rule (``contracts/base.py :: ApiModel``): ``name?: T`` in TypeScript <=> an ``ApiModel`` field declared
``T | None = None`` (left out of the JSON when None). Everything else is always present.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel

from content0.contracts import (
    api,
    base,
    brand,
    calendar,
    design_system,
    figma,
    jobs,
    memory,
    performance,
    planning,
    posting,
    preflight,
    production,
    properties,
    publishing,
    review,
    specs,
)
from content0.contracts.base import ApiModel

TYPES_TS = Path(__file__).resolve().parents[3] / "frontend" / "src" / "api" / "types.ts"
MODULES = (api, design_system, brand, specs, production, jobs, preflight, base,
           calendar, planning, review, properties, memory,          # Phase 2
           publishing, performance,                                 # Phase 4
           posting, figma)                                          # SMA-253
# Modules whose every HTTP shape (ApiModel) must have its object type in types.ts.
API_MODULES = (api, calendar, planning, review, properties, memory, publishing, performance, posting, figma)

# TypeScript name -> the model it mirrors, where the names differ.
RENAMED: dict[str, type[BaseModel]] = {
    "Step": jobs.StepState,
    "StepItem": specs.Step,
    "RefineBody": production.RefineRequest,
}
# Models of contracts/api.py with no object type of their own in types.ts.
NOT_MIRRORED = {
    "Envelope", "ErrorBody", "ErrorEnvelope",                                       # handled by the client
    "PasteSourceCreate", "LinkSourceCreate", "GoogleDocSourceCreate", "FigmaSourceCreate",   # = SourceCreate
    "TextReferenceCreate", "UrlReferenceCreate",                                    # = ReferenceCreate
}

DECLARATION = re.compile(r"^export type (\w+)(?:<[^>]*>)? = (?:(\w+) & )?\{$", re.M)
FIELD = re.compile(r"^  (\w+)(\?)?: ")


def typescript_objects() -> dict[str, tuple[str | None, dict[str, bool]]]:
    """name -> (parent, {field: optional}) for every multi-line ``export type X = {`` in types.ts."""
    text = TYPES_TS.read_text(encoding="utf-8")
    found: dict[str, tuple[str | None, dict[str, bool]]] = {}
    for match in DECLARATION.finditer(text):
        body = text[match.end():text.index("\n};", match.end())]
        fields = {}
        for line in body.splitlines():
            field = FIELD.match(line)          # exactly two spaces: a top-level field, one per line
            if field:
                fields[field.group(1)] = bool(field.group(2))
        found[match.group(1)] = (match.group(2), fields)
    return found


def model_for(name: str) -> type[BaseModel] | None:
    if name in RENAMED:
        return RENAMED[name]
    for module in MODULES:
        candidate = getattr(module, name, None)
        if isinstance(candidate, type) and issubclass(candidate, BaseModel):
            return candidate
    return None


def python_fields(model: type[BaseModel]) -> dict[str, bool]:
    """{field: left out when None} for a contract model."""
    omits = issubclass(model, ApiModel)
    return {name: bool(omits and field.default is None and not field.is_required())
            for name, field in model.model_fields.items()}


def test_types_ts_has_the_shapes_the_parser_expects() -> None:
    objects = typescript_objects()
    assert len(objects) > 90
    assert objects["PostDetail"][0] == "PostSummary" and objects["BrandDetail"][0] == "BrandSummary"
    assert objects["JobView"][1]["error"] is True and objects["JobView"][1]["steps"] is False


def test_every_object_type_matches_its_contract_model_field_for_field() -> None:
    objects = typescript_objects()
    problems = []
    for name, (parent, own_fields) in sorted(objects.items()):
        model = model_for(name)
        if model is None:
            problems.append(f"{name}: no contract model of this name")
            continue
        fields = dict(own_fields)
        if parent:
            fields = {**objects[parent][1], **fields}
        expected = python_fields(model)
        for missing in sorted(set(expected) - set(fields)):
            problems.append(f"{name}.{missing}: in the contract model, missing in types.ts")
        for extra in sorted(set(fields) - set(expected)):
            problems.append(f"{name}.{extra}: in types.ts, not in the contract model")
        for field in sorted(set(fields) & set(expected)):
            if fields[field] != expected[field]:
                problems.append(f"{name}.{field}: optional in {'types.ts' if fields[field] else 'the model'} only")
    assert problems == [], "\n".join(problems)


def test_every_api_model_is_mirrored_in_types_ts() -> None:
    objects = typescript_objects()
    mirrored = set(objects) | {name for name, model in RENAMED.items() if model.__name__ != name}
    renamed_models = {model.__name__ for model in RENAMED.values()}
    missing = []
    for module in API_MODULES:
        for name, value in vars(module).items():
            if not (isinstance(value, type) and issubclass(value, BaseModel)) or value.__module__ != module.__name__:
                continue
            if module is not api and not issubclass(value, ApiModel):
                continue                                   # internal contracts (e.g. TenantSettings, IdeaDraft)
            if name in NOT_MIRRORED or name in mirrored or name in renamed_models:
                continue
            missing.append(f"{module.__name__}.{name}")
    assert missing == []


def test_union_types_of_the_api_are_declared() -> None:
    text = TYPES_TS.read_text(encoding="utf-8")
    for name in ("SourceCreate", "ReferenceCreate", "ColorRule", "Visual", "AnySpec", "Role", "Channel", "Format",
                 "PostStatus", "ProvenanceMap", "ImageSpec", "Weekday", "SlotStatus", "IdeaSource", "IdeaStatus",
                 "BatchStatus", "ItemState", "CurateActionKind", "AnchorKind", "NotificationKind", "PropertyKind",
                 "CandidateStatus", "MemoryKind"):
        assert re.search(rf"^export type {name}\b", text, re.M), name
    for literal in ('"draft" | "in_review" | "changes_requested" | "approved" | "scheduled" | "published" | "archived"',
                    '"linkedin" | "x" | "instagram"',
                    '"shorter" | "punchier" | "proof" | "cta" | "less_salesy" | "story"'):
        assert literal in text
