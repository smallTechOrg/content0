"""Where a post came from (Phase 2): its calendar slot, backlog idea or property item. Complete in P2-0.

A post made from a slot, an idea or a property item is linked when its row is created
(``posts.service.create_linked_posts``) and the link is never changed afterwards. Linking also moves the
slot to ``produced`` (its post's status shows from then on) and marks the idea ``used`` (calendar-planning.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from content0.contracts.api import PostOrigin
from content0.db.models import CalendarSlot, Idea, Post, PropertyItem
from content0.errors import NotFound

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def link_origin(session: Session, post: Post, origin: PostOrigin | None, *, pillar: str | None = None) -> None:
    """Store the origin on a flushed post row and update the slot and idea it came from. Every id must belong
    to the post's brand (``NotFound`` otherwise). ``pillar``: the content pillar the post serves; else the
    slot's, else the idea's."""
    if origin is not None:
        if origin.slot_id:
            slot = session.get(CalendarSlot, origin.slot_id)
            if slot is None or slot.brand_id != post.brand_id or slot.status == "removed":
                raise NotFound("This calendar slot does not exist.")
            slot.post_id = post.id
            slot.status = "produced"
            slot.error = None
            pillar = pillar or slot.pillar
            post.slot_id = slot.id
        if origin.idea_id:
            idea = session.get(Idea, origin.idea_id)
            if idea is None or idea.brand_id != post.brand_id:
                raise NotFound("This idea does not exist.")
            idea.status = "used"
            pillar = pillar or idea.pillar
            post.idea_id = idea.id
        if origin.property_item_id:
            item = session.get(PropertyItem, origin.property_item_id)
            if item is None or item.brand_id != post.brand_id:
                raise NotFound("This property item does not exist.")
            pillar = pillar or item.pillar
            post.property_item_id = item.id
    if pillar:
        post.pillar = pillar.strip()[:120] or None


def origin_of(post: Post) -> PostOrigin | None:
    """The ``origin`` of a post's summary; None for a post made from the create form."""
    if not (post.slot_id or post.idea_id or post.property_item_id):
        return None
    return PostOrigin(slot_id=post.slot_id, idea_id=post.idea_id, property_item_id=post.property_item_id)
