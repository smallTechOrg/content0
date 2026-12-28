"""Review workflow shapes (api.md › Review, Notifications; capabilities/review-workflow.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from content0.contracts.api import PostSummary
from content0.contracts.base import ApiModel, Channel, UtcDateTime

AnchorKind = Literal["post", "caption", "slide"]
CommentKind = Literal["comment", "change_request"]
NotificationKind = Literal["submitted", "changes_requested", "approved", "commented", "batch_proposed"]
ReviewQueueStatus = Literal["in_review", "changes_requested"]

__all__ = [
    "BulkApprove", "BulkApproveResult", "BulkSkipped", "Comment", "CommentAnchor", "CommentCreate",
    "CommentResolve", "MarkRead", "MarkedRead", "Notification", "RequestChanges", "ReviewQueueItem", "UnreadCount",
]


class CommentAnchor(ApiModel):
    """What a comment is about (A64): the whole post, one channel's caption, or one slide of one asset
    (slide 0 for an image; the scene number for a video)."""

    kind: AnchorKind
    channel: Channel | None = None                      # "caption"
    asset_id: str | None = None                         # "slide"
    slide_index: int | None = Field(default=None, ge=0, le=20)   # "slide"

    @model_validator(mode="after")
    def _complete(self) -> CommentAnchor:
        if self.kind == "caption" and (self.channel is None or self.asset_id or self.slide_index is not None):
            raise ValueError("a caption anchor names exactly one channel")
        if self.kind == "slide" and (not self.asset_id or self.slide_index is None or self.channel):
            raise ValueError("a slide anchor names asset_id and slide_index")
        if self.kind == "post" and (self.channel or self.asset_id or self.slide_index is not None):
            raise ValueError("a post anchor names nothing else")
        return self


class Comment(ApiModel):
    id: str
    post_id: str
    parent_id: str | None                               # a reply in a thread
    kind: CommentKind
    anchor: CommentAnchor
    body: str
    author_sub: str
    author_name: str
    revision: int                                       # the post revision it was written on
    resolved: bool
    resolved_by: str | None
    resolved_at: UtcDateTime | None
    created_at: UtcDateTime


class CommentCreate(ApiModel):
    body: str = Field(min_length=1, max_length=2000)
    anchor: CommentAnchor = CommentAnchor(kind="post")
    parent_id: str | None = None


class CommentResolve(ApiModel):
    resolved: bool = True


class RequestChanges(ApiModel):
    """``in_review`` -> ``changes_requested``: the comment is required (it becomes a ``change_request``)."""

    comment: str = Field(min_length=3, max_length=2000)
    anchor: CommentAnchor = CommentAnchor(kind="post")


class ReviewQueueItem(PostSummary):
    author_sub: str
    author_name: str
    submitted_at: UtcDateTime | None
    open_comments: int
    bulk_approvable: bool                               # every slide passes, no running job, status in_review


class BulkApprove(ApiModel):
    post_ids: list[str] = Field(min_length=1, max_length=50)


class BulkSkipped(ApiModel):
    post_id: str
    reason: str


class BulkApproveResult(ApiModel):
    approved: list[str]
    skipped: list[BulkSkipped]


class Notification(ApiModel):
    id: str
    kind: NotificationKind
    subject_type: Literal["post", "weekly_batch"]
    subject_id: str
    title: str                                          # one plain sentence, e.g. "Changes requested on …"
    body: str                                           # the comment, when there is one; else ""
    actor_name: str
    read: bool
    created_at: UtcDateTime


class UnreadCount(ApiModel):
    unread: int


class MarkRead(ApiModel):
    """Mark some of the caller's notifications read (``ids``), or all of them (``all``)."""

    ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    all: bool = False

    @model_validator(mode="after")
    def _one(self) -> MarkRead:
        if bool(self.ids) == self.all:
            raise ValueError("give either ids or all")
        return self


class MarkedRead(ApiModel):
    marked: int
