"""Brands, versions, readiness and the bundle."""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from content0.brands import assets
from content0.brands.assets import brand_row
from content0.clock import utc_now
from content0.contracts.api import (
    BrandDetail,
    BrandSummary,
    BrandVersionDetail,
    BrandVersionSummary,
    LogoPresence,
    Readiness,
    SaveVersionRequest,
    ValidateResponse,
)
from content0.contracts.brand import BrandBundle, BrandProfile, FontRef, LogoRef, ProvenanceEntry
from content0.contracts.design_system import DesignIssue, DesignSystem
from content0.db import models
from content0.db.session import tenant_session
from content0.deps import get_deps
from content0.design.defaults import default_profile, resolve_text_role, starter_design_system
from content0.design.validate import font_available, has_errors, validate_design_system
from content0.errors import BrandNotReady, Conflict, NotFound, ValidationFailed
from content0.fonts.catalog import FONT_MIMES, BundledFamily, bundled_families, find_bundled_family
from content0.tenancy.context import TenantContext

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# Design-system fields whose entries are one editable group each (A19); the rest is one group per field.
_PER_ITEM_FIELDS = frozenset({"palette", "color_rules", "sizes", "preflight", "modes", "text_roles"})
_NESTED_FIELDS = frozenset({"anatomy", "visuals"})
_MISSING = object()
# A refresh proposal keeps, beside its provenance, the entry of the value the sources now give for every
# hand-edited group, under this prefix plus the pointer. Never a JSON pointer, never sent out.
TAKEN_PREFIX = "@new"


# --- readiness -------------------------------------------------------------------------------------------

def _named_families(design: DesignSystem) -> list[str]:
    names = [*design.fonts.families, *(role.family for role in design.text_roles.values())]
    if design.fonts.on_missing == "fallback" and design.fonts.fallback_family:
        names.append(design.fonts.fallback_family)
    return list(dict.fromkeys(name for name in names if name))


def compute_readiness(design: DesignSystem | None, *, has_version: bool, fonts: list[FontRef],
                      logos: dict[str, LogoRef], attachable: set[str] | None = None) -> Readiness:
    """The checklist for a design system against the brand's files. ``attachable`` are families that count
    as present without a file (the bundled ones, while a design system is still being edited)."""
    presence = LogoPresence(light="light" in logos, dark="dark" in logos)
    if design is None:
        return Readiness(ready=False, has_version=has_version, fonts_missing=[], logos=presence,
                         logos_missing=[], issues=[])
    attachable = attachable or set()
    issues = validate_design_system(design, fonts=fonts, bundled_families=attachable, logos=logos)
    missing: list[str] = []
    for family in design.fonts.families:
        if family and family not in attachable and not any(font.family == family for font in fonts):
            missing.append(family)
    for role in design.text_roles.values():
        if role.family and not font_available(role.family, role.weight, role.style, fonts, attachable):
            missing.append(role.family)
    logos_missing: list[str] = []
    if design.region("logo") is not None:
        for ground in ("light", "dark"):
            if ground not in logos and any(mode.logo_ground == ground for mode in design.modes.values()):
                logos_missing.append(ground)
    return Readiness(ready=has_version and not has_errors(issues), has_version=has_version,
                     fonts_missing=list(dict.fromkeys(missing)), logos=presence,
                     logos_missing=logos_missing, issues=issues)  # type: ignore[arg-type]


def _design_of(version: models.BrandVersion | None) -> DesignSystem | None:
    if version is None:
        return None
    try:
        return DesignSystem.model_validate(version.design_system)
    except ValidationError:
        return None


def _profile_of(version: models.BrandVersion | None) -> BrandProfile | None:
    if version is None:
        return None
    try:
        return BrandProfile.model_validate(version.profile)
    except ValidationError:
        return None


def _current_version(session: Session, brand: models.Brand) -> models.BrandVersion | None:
    if not brand.current_version_id:
        return None
    version = session.get(models.BrandVersion, brand.current_version_id)
    return version if version is not None and version.brand_id == brand.id else None


def _readiness(session: Session, brand: models.Brand, version: models.BrandVersion | None) -> Readiness:
    design = _design_of(version)
    readiness_ = compute_readiness(design, has_version=version is not None,
                                   fonts=assets.font_refs_of(list(brand.fonts)),
                                   logos=assets.logo_refs_of(list(brand.logos)))
    if version is not None and design is None:
        readiness_.ready = False
        readiness_.issues = [DesignIssue(path="", code="invalid_design_system", severity="error",
                                         message="The saved design system cannot be read. Save it again.")]
    return readiness_


def readiness(ctx: TenantContext, brand_id: str) -> Readiness:
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        return _readiness(session, brand, _current_version(session, brand))


# --- brands ----------------------------------------------------------------------------------------------

def _summary_fields(session: Session, brand: models.Brand,
                    version: models.BrandVersion | None) -> dict[str, Any]:
    post_count = session.scalar(select(func.count(models.Post.id)).where(models.Post.brand_id == brand.id)) or 0
    source_count = session.scalar(
        select(func.count(models.BrandSource.id)).where(models.BrandSource.brand_id == brand.id)) or 0
    return {
        "id": brand.id, "name": brand.name, "status": "active" if version is not None else "draft",
        "version": version.number if version is not None else None, "post_count": post_count,
        "source_count": source_count, "updated_at": brand.updated_at,
        "readiness": _readiness(session, brand, version),
    }


def _detail(ctx: TenantContext, brand_id: str) -> BrandDetail:
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        version = _current_version(session, brand)
        fields = _summary_fields(session, brand, version)
        pending = session.scalar(
            select(models.BrandProposal.id)
            .where(models.BrandProposal.brand_id == brand.id, models.BrandProposal.status == "ready")
            .order_by(models.BrandProposal.created_at.desc(), models.BrandProposal.id.desc()).limit(1))
        fonts, logos = list(brand.fonts), list(brand.logos)
        profile, design = _profile_of(version), _design_of(version)
        provenance = _provenance_of(version.provenance if version is not None else {})
        version_id = version.id if version is not None else None
        session.expunge_all()
    return BrandDetail(**fields, version_id=version_id, profile=profile, design_system=design,
                       provenance=provenance, fonts=assets.font_views(ctx, fonts),
                       logos=assets.logo_views(ctx, logos), pending_proposal_id=pending)


def _provenance_of(stored: dict[str, Any] | None) -> dict[str, ProvenanceEntry]:
    entries: dict[str, ProvenanceEntry] = {}
    for pointer, value in (stored or {}).items():
        try:
            entries[pointer] = ProvenanceEntry.model_validate(value)
        except ValidationError:
            continue
    return entries


def _check_name_free(session: Session, name: str, *, except_id: str | None = None) -> None:
    query = select(models.Brand.id).where(func.lower(models.Brand.name) == name.lower(),
                                          models.Brand.archived_at.is_(None))
    if except_id is not None:
        query = query.where(models.Brand.id != except_id)
    if session.scalar(query.limit(1)) is not None:
        raise Conflict(message="A brand with this name already exists.", hint="Pick another name.")


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not 1 <= len(cleaned) <= 80:
        raise ValidationFailed("name: a brand name has 1 to 80 characters.")
    return cleaned


def create_brand(ctx: TenantContext, name: str) -> BrandSummary:
    """Create a draft brand. ``Conflict`` on a duplicate name among brands that are not archived."""
    cleaned = _clean_name(name)
    with tenant_session(ctx) as session:
        _check_name_free(session, cleaned)
        brand = models.Brand(name=cleaned, status="draft")
        session.add(brand)
        session.flush()
        return BrandSummary(**_summary_fields(session, brand, None))


def get_brand(ctx: TenantContext, brand_id: str) -> BrandDetail:
    return _detail(ctx, brand_id)


def list_brands(ctx: TenantContext, limit: int = 20, offset: int = 0) -> tuple[list[BrandSummary], int]:
    """Brands that are not archived, by name."""
    with tenant_session(ctx) as session:
        live = models.Brand.archived_at.is_(None)
        total = session.scalar(select(func.count(models.Brand.id)).where(live)) or 0
        rows = session.scalars(select(models.Brand).where(live)
                               .order_by(func.lower(models.Brand.name), models.Brand.id)
                               .limit(limit).offset(offset)).all()
        return [BrandSummary(**_summary_fields(session, brand, _current_version(session, brand)))
                for brand in rows], total


def rename_brand(ctx: TenantContext, brand_id: str, name: str) -> BrandDetail:
    cleaned = _clean_name(name)
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        _check_name_free(session, cleaned, except_id=brand.id)
        brand.name = cleaned
    return _detail(ctx, brand_id)


def archive_brand(ctx: TenantContext, brand_id: str) -> None:
    """Hide the brand. Its posts stay readable."""
    with tenant_session(ctx) as session:
        brand_row(session, brand_id).archived_at = utc_now()


# --- provenance on save ------------------------------------------------------------------------------------

def _escape(key: Any) -> str:
    return str(key).replace("~", "~0").replace("/", "~1")


def group_pointers(document: dict[str, Any]) -> list[str]:
    """The JSON pointers of every editable group of ``{"profile": …, "design_system": …}`` (A19)."""
    pointers = [f"/profile/{_escape(key)}" for key in document.get("profile") or {}]
    for key, value in (document.get("design_system") or {}).items():
        base = f"/design_system/{_escape(key)}"
        if key in _PER_ITEM_FIELDS and isinstance(value, list):
            pointers.extend(f"{base}/{index}" for index in range(len(value)))
        elif key in _PER_ITEM_FIELDS and isinstance(value, dict):
            pointers.extend(f"{base}/{_escape(item)}" for item in value)
        elif key in _NESTED_FIELDS and isinstance(value, dict):
            for sub, sub_value in value.items():
                if isinstance(sub_value, list):
                    pointers.extend(f"{base}/{_escape(sub)}/{index}" for index in range(len(sub_value)))
                else:
                    pointers.append(f"{base}/{_escape(sub)}")
        elif key != "schema_version":
            pointers.append(base)
    return pointers


def resolve_pointer(document: Any, pointer: str) -> Any:
    """The value at a JSON pointer, or the ``_MISSING`` marker."""
    current = document
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and token in current:
            current = current[token]
        elif isinstance(current, list) and token.isdigit() and int(token) < len(current):
            current = current[int(token)]
        else:
            return _MISSING
    return current


def merge_provenance(new: dict[str, Any], base: dict[str, Any], shown: dict[str, Any], *,
                     base_is_default: bool, taken: dict[str, tuple[Any, dict[str, Any]]] | None = None,
                     ) -> dict[str, Any]:
    """Provenance for a version about to be saved.

    Every group whose value differs from ``base`` (what the person started from) is marked ``manual``;
    unchanged groups keep the entry they were shown with. Entries for groups that no longer exist are
    dropped. With ``base_is_default`` unchanged groups with no entry are marked ``default``.

    ``taken`` maps a pointer to (value, entry): a group whose new value is exactly that value was not typed
    by the person but taken from a refresh ("Take new"), and gets that entry instead of ``manual``."""
    now = utc_now()
    taken = taken or {}
    result: dict[str, Any] = {}
    pointers = list(dict.fromkeys([*group_pointers(new), *shown]))
    for pointer in pointers:
        value = resolve_pointer(new, pointer)
        if value is _MISSING:
            continue
        before = resolve_pointer(base, pointer)
        entry = shown.get(pointer)
        if pointer in taken and before != value and taken[pointer][0] == value:
            result[pointer] = taken[pointer][1]
        elif before is _MISSING or before != value:
            result[pointer] = ProvenanceEntry(status="manual", updated_at=now).model_dump(mode="json")
        elif entry is not None:
            result[pointer] = entry
        elif base_is_default:
            result[pointer] = ProvenanceEntry(status="default", updated_at=now).model_dump(mode="json")
    return result


def _normalised(profile: Any, design: Any) -> dict[str, Any]:
    """Stored JSON passed through the models, so equal content compares equal."""
    try:
        profile = BrandProfile.model_validate(profile).model_dump(mode="json")
    except ValidationError:
        profile = profile if isinstance(profile, dict) else {}
    try:
        design = DesignSystem.model_validate(design).model_dump(mode="json")
    except ValidationError:
        design = design if isinstance(design, dict) else {}
    return {"profile": profile, "design_system": design}


def _set_pointer(document: Any, pointer: str, value: Any) -> bool:
    tokens = [raw.replace("~1", "/").replace("~0", "~") for raw in pointer.split("/")[1:]]
    current = document
    for token in tokens[:-1]:
        if isinstance(current, dict) and token in current:
            current = current[token]
        elif isinstance(current, list) and token.isdigit() and int(token) < len(current):
            current = current[int(token)]
        else:
            return False
    last = tokens[-1] if tokens else ""
    if isinstance(current, dict):
        current[last] = value
        return True
    if isinstance(current, list) and last.isdigit() and int(last) < len(current):
        current[int(last)] = value
        return True
    return False


def _taken_new(proposal: models.BrandProposal, base: dict[str, Any]) -> dict[str, tuple[Any, dict[str, Any]]]:
    """Per hand-edited group of a refresh proposal: the value the sources now give (as it compares once
    saved) and the provenance entry it was read with."""
    stored = {key[len(TAKEN_PREFIX):]: value for key, value in (proposal.provenance or {}).items()
              if key.startswith(TAKEN_PREFIX)}
    found: dict[str, tuple[Any, dict[str, Any]]] = {}
    for change in proposal.changes or []:
        if not isinstance(change, dict) or not change.get("kept_manual") or change.get("after") is None:
            continue
        pointer = str(change.get("path") or "")
        trial = copy.deepcopy(base)
        if not _set_pointer(trial, pointer, copy.deepcopy(change["after"])):
            continue
        value = resolve_pointer(_normalised(trial["profile"], trial["design_system"]), pointer)
        if value is _MISSING:
            continue
        entry = stored.get(pointer) or ProvenanceEntry(
            status="inferred", note="Taken from the sources at the last refresh.",
            updated_at=utc_now()).model_dump(mode="json")
        found[pointer] = (value, entry)
    return found


# --- versions ----------------------------------------------------------------------------------------------

def _attach_named_bundled(ctx: TenantContext, brand_id: str, design: DesignSystem) -> None:
    for name in _named_families(design):
        family = find_bundled_family(name)
        if family is not None:
            assets.attach_bundled_font(ctx, brand_id, family.key)    # skips styles already attached


def _insert_version(session: Session, brand: models.Brand, *, profile: dict[str, Any], design: dict[str, Any],
                    provenance: dict[str, Any], note: str, proposal_id: str | None,
                    created_by: str) -> models.BrandVersion:
    last = session.scalar(select(func.max(models.BrandVersion.number))
                          .where(models.BrandVersion.brand_id == brand.id)) or 0
    version = models.BrandVersion(brand_id=brand.id, number=last + 1, profile=profile, design_system=design,
                                  provenance=provenance, note=note, proposal_id=proposal_id,
                                  created_by=created_by)
    session.add(version)
    session.flush()
    brand.current_version_id = version.id
    brand.status = "active"
    brand.updated_at = utc_now()
    return version


def save_version(ctx: TenantContext, brand_id: str, body: SaveVersionRequest) -> BrandDetail:
    """Validate, save a new immutable version and attach the bundled fonts the design system names.

    The first version saved without a proposal starts from the starter design system: its untouched groups
    are marked ``default``, the ones the person changed ``manual``.

    ``ValidationFailed`` with ``details.issues`` when any issue has severity ``error``."""
    new = {"profile": body.profile.model_dump(mode="json"),
           "design_system": body.design_system.model_dump(mode="json")}
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        issues = validate_design_system(body.design_system, fonts=assets.font_refs_of(list(brand.fonts)),
                                        bundled_families=bundled_families(),
                                        logos=assets.logo_refs_of(list(brand.logos)))
        if has_errors(issues):
            raise ValidationFailed(
                "The design system has problems that must be fixed before it can be saved.",
                details={"issues": [issue.model_dump(mode="json") for issue in issues]})
        current = _current_version(session, brand)
        proposal = None
        if body.proposal_id:
            proposal = session.get(models.BrandProposal, body.proposal_id)
            if proposal is None or proposal.brand_id != brand.id:
                raise NotFound("This proposal does not exist.")
        taken: dict[str, tuple[Any, dict[str, Any]]] = {}
        if proposal is not None:
            base, default_base = _normalised(proposal.profile, proposal.design_system), False
            base_provenance = {pointer: entry for pointer, entry in (proposal.provenance or {}).items()
                               if not pointer.startswith(TAKEN_PREFIX)}
            taken = _taken_new(proposal, base)
        elif current is not None:
            base, base_provenance, default_base = (_normalised(current.profile, current.design_system),
                                                   dict(current.provenance or {}), False)
        else:
            base = {"profile": default_profile(brand.name).model_dump(mode="json"),
                    "design_system": starter_design_system().model_dump(mode="json")}
            base_provenance, default_base = {}, True
        source_count = session.scalar(
            select(func.count(models.BrandSource.id))
            .where(models.BrandSource.brand_id == brand.id, models.BrandSource.status == "ready")) or 0
    shown = ({pointer: entry.model_dump(mode="json") for pointer, entry in body.provenance.items()}
             if body.provenance is not None else base_provenance)
    provenance = merge_provenance(new, base, shown, base_is_default=default_base, taken=taken)
    note = (body.note or "").strip()[:2000]
    if not note and body.proposal_id:
        note = f"Imported from {source_count} source{'' if source_count == 1 else 's'}"

    _attach_named_bundled(ctx, brand_id, body.design_system)
    try:
        with tenant_session(ctx) as session:
            brand = brand_row(session, brand_id)
            _insert_version(session, brand, profile=new["profile"], design=new["design_system"],
                            provenance=provenance, note=note, proposal_id=body.proposal_id,
                            created_by=ctx.actor.sub)
            if body.proposal_id:
                proposal = session.get(models.BrandProposal, body.proposal_id)
                if proposal is not None:
                    proposal.status = "applied"
    except IntegrityError as exc:
        raise Conflict(message="Someone else saved this brand at the same moment. Try again.") from exc
    return _detail(ctx, brand_id)


def _version_row(session: Session, brand_id: str, version_id: str) -> models.BrandVersion:
    version = session.get(models.BrandVersion, version_id)
    if version is None or version.brand_id != brand_id:
        raise NotFound("This version does not exist.")
    return version


def list_versions(ctx: TenantContext, brand_id: str, limit: int = 20,
                  offset: int = 0) -> tuple[list[BrandVersionSummary], int]:
    """Newest first."""
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        mine = models.BrandVersion.brand_id == brand.id
        total = session.scalar(select(func.count(models.BrandVersion.id)).where(mine)) or 0
        rows = session.scalars(select(models.BrandVersion).where(mine)
                               .order_by(models.BrandVersion.number.desc()).limit(limit).offset(offset)).all()
        return [BrandVersionSummary(id=row.id, number=row.number, note=row.note, created_by=row.created_by,
                                    created_at=row.created_at, current=row.id == brand.current_version_id)
                for row in rows], total


def get_version(ctx: TenantContext, brand_id: str, version_id: str) -> BrandVersionDetail:
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        version = _version_row(session, brand_id, version_id)
        return BrandVersionDetail(profile=BrandProfile.model_validate(version.profile),
                                  design_system=DesignSystem.model_validate(version.design_system),
                                  provenance=_provenance_of(version.provenance), number=version.number,
                                  note=version.note)


def restore_version(ctx: TenantContext, brand_id: str, version_id: str) -> BrandDetail:
    """A new version with the content of an earlier one. Nothing is rewritten."""
    with tenant_session(ctx) as session:
        brand_row(session, brand_id)
        old = _version_row(session, brand_id, version_id)
        design = _design_of(old)
    if design is not None:
        _attach_named_bundled(ctx, brand_id, design)
    try:
        with tenant_session(ctx) as session:
            brand = brand_row(session, brand_id)
            old = _version_row(session, brand_id, version_id)
            _insert_version(session, brand, profile=dict(old.profile), design=dict(old.design_system),
                            provenance=dict(old.provenance or {}), note=f"Restored from version {old.number}",
                            proposal_id=None, created_by=ctx.actor.sub)
    except IntegrityError as exc:
        raise Conflict(message="Someone else saved this brand at the same moment. Try again.") from exc
    return _detail(ctx, brand_id)


def validate_design(ctx: TenantContext, brand_id: str, design: DesignSystem) -> ValidateResponse:
    """Issues and the checklist for a design system that is being edited; never saves. Bundled families
    count as present, because saving attaches them."""
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        has_version = _current_version(session, brand) is not None
        fonts = assets.font_refs_of(list(brand.fonts))
        logos = assets.logo_refs_of(list(brand.logos))
    result = compute_readiness(design, has_version=has_version, fonts=fonts, logos=logos,
                               attachable=bundled_families())
    return ValidateResponse(issues=result.issues, readiness=result)


# --- the bundle --------------------------------------------------------------------------------------------

def load_bundle(ctx: TenantContext, brand_id: str, version_id: str | None = None) -> BrandBundle:
    """Everything the renderer, preflight and agent need. Raises
    ``BrandNotReady(code="brand_not_ready", details=readiness)`` (``details`` is the readiness as JSON).

    An archived brand still loads, so its posts stay readable and can be rendered again."""
    with tenant_session(ctx) as session:
        brand = session.get(models.Brand, brand_id)
        if brand is None:
            raise NotFound("This brand does not exist.")
        version = (_version_row(session, brand_id, version_id) if version_id
                   else _current_version(session, brand))
        state = _readiness(session, brand, version)
        profile, design = _profile_of(version), _design_of(version)
        if version is None or profile is None or design is None or not state.ready:
            raise BrandNotReady(details=state.model_dump(mode="json"))
        return BrandBundle(brand_id=brand.id, brand_name=brand.name, version_id=version.id,
                           version=version.number, profile=profile, design=design,
                           fonts=assets.font_refs_of(list(brand.fonts)),
                           logos=assets.logo_refs_of(list(brand.logos)))


def _transient_bundled_fonts(ctx: TenantContext, brand_id: str, family: BundledFamily) -> list[FontRef]:
    """Files of a bundled family the brand has not attached yet, stored as short-lived ``preview`` files so
    an unsaved design system can be previewed (nothing becomes brand truth before a save)."""
    files = get_deps().files
    refs: list[FontRef] = []
    for file in family.files:
        with tenant_session(ctx) as session:
            file_id = session.scalar(
                select(models.AssetFile.id)
                .where(models.AssetFile.kind == "preview", models.AssetFile.brand_id == brand_id,
                       models.AssetFile.sha256 == file.sha256).limit(1))
        if file_id is None:
            ext = file.file.rsplit(".", 1)[-1].lower()
            file_id = files.put(ctx, kind="preview", data=family.path(file).read_bytes(), ext=ext,
                                mime=FONT_MIMES.get(ext, "application/octet-stream"), brand_id=brand_id,
                                meta={"bundled_key": family.key}).id
        refs.append(FontRef(id=f"preview-{family.key}-{len(refs)}", family=family.family,
                            weight_min=file.weight_min, weight_max=file.weight_max, style=file.style,
                            file_id=file_id, source="bundled"))
    return refs


def preview_bundle(ctx: TenantContext, brand_id: str, design: DesignSystem | None, *, visual_type: str,
                   mode: str, size_key: str) -> BrandBundle:
    """The bundle for one sample render of a design system that may be unsaved (the saved one when
    ``design`` is None), with ``default_mode`` set to the chosen mode.

    ``ValidationFailed`` for an unknown visual type, mode or size; ``BrandNotReady`` when a font or the logo
    for that mode is missing."""
    with tenant_session(ctx) as session:
        brand = brand_row(session, brand_id)
        version = _current_version(session, brand)
        fonts = assets.font_refs_of(list(brand.fonts))
        logos = assets.logo_refs_of(list(brand.logos))
        profile = _profile_of(version) or default_profile(brand.name)
        saved = _design_of(version)
        name, version_id, number = brand.name, version.id if version else "", version.number if version else 0
    chosen = design or saved
    if chosen is None:
        raise BrandNotReady("Save a design system, or send one, to see a preview.",
                            details=compute_readiness(None, has_version=False, fonts=fonts,
                                                      logos=logos).model_dump(mode="json"))
    if mode not in chosen.modes:
        raise ValidationFailed(f"mode: the design system has no mode '{mode}'.")
    if chosen.size(size_key) is None:
        raise ValidationFailed(f"size_key: the design system has no size '{size_key}'.")
    if chosen.allowed_visual(visual_type) is None:
        raise ValidationFailed(f"visual_type: the design system does not allow '{visual_type}'.")

    have = {font.family for font in fonts}
    for family_name in _named_families(chosen):
        family = find_bundled_family(family_name)
        if family is not None and family.family not in have:
            fonts = [*fonts, *_transient_bundled_fonts(ctx, brand_id, family)]
            have.add(family.family)

    state = compute_readiness(chosen, has_version=version_id != "", fonts=fonts, logos=logos)
    details = state.model_dump(mode="json")
    if chosen.fonts.on_missing == "fail" or not chosen.fonts.fallback_family:
        for role_name in chosen.text_roles:
            role = resolve_text_role(chosen, role_name)
            if role is not None and role.family and not font_available(role.family, role.weight, role.style,
                                                                       fonts, set()):
                raise BrandNotReady(f"{role.family} has no font file for weight {role.weight}. "
                                    "Upload it or pick a bundled font.", details=details)
    # no logo for this ground: the renderer draws the brand name as a wordmark in its place (A132)
    preview_design = chosen.model_copy(update={"default_mode": mode})
    return BrandBundle(brand_id=brand_id, brand_name=name, version_id=version_id or "preview", version=number,
                       profile=profile, design=preview_design, fonts=fonts, logos=logos)
