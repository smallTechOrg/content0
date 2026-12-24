"""Base classes and the small shared vocabulary of the contract models."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, PlainSerializer, model_serializer

from content0.clock import ensure_utc, iso_z

Channel = Literal["linkedin", "x", "instagram"]
Format = Literal["image", "carousel", "video"]
AssetKind = Literal["image", "carousel", "video", "animation"]     # an animation is a video post (P3-B)
# Phase 2 adds "changes_requested" and "archived"; Phase 4 adds "scheduled" and "published".
PostStatus = Literal["draft", "in_review", "changes_requested", "approved", "scheduled", "published", "archived"]

# Timezone-aware UTC in Python; ISO 8601 ending in "Z" in JSON (A57).
UtcDateTime = Annotated[
    datetime,
    AfterValidator(ensure_utc),
    PlainSerializer(iso_z, return_type=str, when_used="json"),
]


class Contract(BaseModel):
    """Every contract model: unknown fields are an error."""

    model_config = ConfigDict(extra="forbid")


class ApiModel(Contract):
    """A shape of ``api.md``.

    Rule for optional fields, matching the TypeScript notation of the spec:
    a field declared ``name: T | None = None`` is ``name?: T`` and is left out of the JSON when it is None;
    a field declared ``name: T | None`` (no default) is ``name: T | null`` and is always present.
    """

    @model_serializer(mode="wrap")
    def _omit_unset_optionals(self, handler: Any) -> Any:
        data = handler(self)
        if isinstance(data, dict):
            for name, field in type(self).model_fields.items():
                if field.default is None and not field.is_required() and data.get(name, 0) is None:
                    data.pop(name, None)
        return data


class ErrorInfo(ApiModel):
    code: str
    message: str
    hint: str | None = None
