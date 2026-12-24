// The review panel of the post page (spec/ui.md › Later phases › Review; slice P2-G): the "changes requested"
// note with its comment, "Request changes" (admin, a comment is required), and the comment threads anchored to
// the post, a caption or a slide. Approving stays the header's "Approve" (Phase 1 status actions, with the
// override reason when a check failed).
import { useQuery } from "@tanstack/react-query";

import { api } from "../../../api/client";
import type { Comment, Page, PostDetail } from "../../../api/types";
import { useSession } from "../../../app/session";
import { ErrorNote } from "../../../ui";
import { reviewKeys } from "../../review/keys";
import { formatWhen, Loading, Section } from "../shared";
import { anchorLabel } from "./anchors";
import { CommentThreads } from "./CommentThreads";
import { RequestChanges } from "./RequestChanges";

export type PostReviewProps = {
  post: PostDetail;
  /** Call after a change that moves the post (request changes): the page reloads the post. */
  onChanged: () => void;
};

function latestChangeRequest(comments: Comment[]): Comment | undefined {
  let found: Comment | undefined;
  for (const comment of comments) {
    if (comment.kind === "change_request" && (!found || comment.created_at >= found.created_at)) found = comment;
  }
  return found;
}

export function PostReview({ post, onChanged }: PostReviewProps) {
  const { can } = useSession();
  const comments = useQuery({
    queryKey: reviewKeys.comments(post.id),
    queryFn: () => api.get<Page<Comment>>(`/review/posts/${encodeURIComponent(post.id)}/comments`, { include_resolved: true }),
  });
  const items = comments.data?.items ?? [];
  const request = post.status === "changes_requested" ? latestChangeRequest(items) : undefined;
  const openCount = items.filter((comment) => !comment.resolved && comment.parent_id === null).length;

  return (
    <Section
      title="Review and comments"
      testId="post-review"
      note={comments.data ? (openCount === 1 ? "1 open thread" : `${openCount} open threads`) : undefined}
    >
      <div className="grid min-w-0 gap-4">
        {post.status === "changes_requested" ? (
          <div role="status" data-testid="changes-requested-note" className="min-w-0 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            <p className="font-semibold">Changes requested</p>
            {request ? (
              <>
                <p className="mt-1 whitespace-pre-wrap break-words" data-testid="changes-requested-comment">
                  {request.body}
                </p>
                <p className="mt-1 text-xs text-amber-800">
                  {request.author_name || request.author_sub} · {formatWhen(request.created_at)} · {anchorLabel(request.anchor, post)}
                </p>
              </>
            ) : comments.isPending ? (
              <p className="mt-1">Loading the comment…</p>
            ) : (
              <p className="mt-1">The comment that asked for changes is not available.</p>
            )}
            {can("editor") ? <p className="mt-2 text-xs">Make the changes, then submit the post for review again.</p> : null}
          </div>
        ) : null}

        {can("admin") && post.status === "in_review" ? <RequestChanges post={post} onChanged={onChanged} /> : null}

        {comments.isPending ? (
          <Loading label="Loading comments…" />
        ) : comments.error ? (
          <ErrorNote error={comments.error} onRetry={() => void comments.refetch()} testId="comments-error" />
        ) : (
          <CommentThreads post={post} comments={items} />
        )}
      </div>
    </Section>
  );
}
