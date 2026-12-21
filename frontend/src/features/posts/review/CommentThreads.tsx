// Comment threads on a post: anchored to the post, a caption or a slide; reply, resolve and reopen; a
// "show resolved" toggle; a form for a new comment. Viewers comment; editors and admins also resolve.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { api } from "../../../api/client";
import type { Comment, CommentCreate, CommentResolve, PostDetail } from "../../../api/types";
import { useSession } from "../../../app/session";
import { Badge, Button, ErrorNote, Select, TextArea, useToast } from "../../../ui";
import { COMMENT_MAX, reviewKeys } from "../../review/keys";
import { formatWhen } from "../shared";
import { anchorKey, anchorLabel, anchorOptions } from "./anchors";

type Thread = { root: Comment; replies: Comment[] };

function threadsOf(comments: Comment[]): Thread[] {
  const ids = new Set(comments.map((comment) => comment.id));
  const threads: Thread[] = [];
  const byId = new Map<string, Thread>();
  for (const comment of comments) {
    if (comment.parent_id === null || !ids.has(comment.parent_id)) {
      const thread = { root: comment, replies: [] };
      threads.push(thread);
      byId.set(comment.id, thread);
    }
  }
  for (const comment of comments) {
    if (comment.parent_id !== null && ids.has(comment.parent_id)) byId.get(comment.parent_id)?.replies.push(comment);
  }
  return threads;
}

function useCommentMutation(postId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: CommentCreate) => api.post<Comment>(`/review/posts/${encodeURIComponent(postId)}/comments`, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: reviewKeys.comments(postId) });
      void client.invalidateQueries({ queryKey: reviewKeys.queueAll });
    },
  });
}

function CommentBody({ comment, post, testId }: { comment: Comment; post: PostDetail; testId: string }) {
  return (
    <div className="min-w-0" data-testid={testId} data-comment-id={comment.id} data-kind={comment.kind}>
      <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
        <span className="font-medium text-slate-800" data-testid="comment-author">
          {comment.author_name || comment.author_sub}
        </span>
        <span>{formatWhen(comment.created_at)}</span>
        {comment.revision > 0 && comment.revision !== post.revision ? <span>on revision {comment.revision}</span> : null}
        {comment.kind === "change_request" ? <Badge tone="warning">Change request</Badge> : null}
      </p>
      <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-900" data-testid="comment-body">
        {comment.body}
      </p>
    </div>
  );
}

function ReplyForm({ post, thread, onDone }: { post: PostDetail; thread: Thread; onDone: () => void }) {
  const id = useId();
  const [text, setText] = useState("");
  const [tried, setTried] = useState(false);
  const send = useCommentMutation(post.id);
  const empty = text.trim().length === 0;
  return (
    <form
      className="mt-2 grid min-w-0 gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (empty) return;
        send.mutate(
          { body: text.trim(), anchor: thread.root.anchor, parent_id: thread.root.id },
          {
            onSuccess: () => {
              setText("");
              setTried(false);
              onDone();
            },
          },
        );
      }}
    >
      <label htmlFor={id} className="sr-only">
        Reply
      </label>
      <TextArea id={id} data-testid="comment-reply-input" rows={2} maxLength={COMMENT_MAX} placeholder="Write a reply" value={text} disabled={send.isPending} autoFocus onChange={(event) => setText(event.target.value)} />
      {tried && empty ? (
        <p role="alert" className="text-xs text-rose-700" data-testid="comment-reply-invalid">
          Write a reply first.
        </p>
      ) : null}
      {send.error ? <ErrorNote error={send.error} testId="comment-reply-error" /> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" data-testid="comment-reply-submit" loading={send.isPending}>
          Reply
        </Button>
        <Button size="sm" variant="secondary" disabled={send.isPending} onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function ThreadView({ post, thread, canResolve }: { post: PostDetail; thread: Thread; canResolve: boolean }) {
  const client = useQueryClient();
  const toast = useToast();
  const [replying, setReplying] = useState(false);
  const { root, replies } = thread;
  const resolve = useMutation({
    mutationFn: (body: CommentResolve) => api.post<Comment>(`/review/comments/${encodeURIComponent(root.id)}/resolve`, body),
    onSuccess: (_comment, body) => {
      void client.invalidateQueries({ queryKey: reviewKeys.comments(post.id) });
      void client.invalidateQueries({ queryKey: reviewKeys.queueAll });
      toast.show(body.resolved ? "Thread resolved" : "Thread reopened", "success");
    },
  });
  return (
    <li
      data-testid="comment-thread"
      data-comment-id={root.id}
      data-resolved={root.resolved}
      data-anchor={anchorKey(root.anchor)}
      className={`min-w-0 rounded-md border p-3 ${root.resolved ? "border-slate-200 bg-slate-50" : root.kind === "change_request" ? "border-amber-200 bg-white" : "border-slate-200 bg-white"}`}
    >
      <div className="mb-2 flex min-w-0 flex-wrap items-center gap-2">
        <Badge tone="info" data-testid="comment-thread-anchor">
          {anchorLabel(root.anchor, post)}
        </Badge>
        {root.resolved ? (
          <Badge tone="success" data-testid="comment-thread-resolved">
            Resolved
          </Badge>
        ) : null}
      </div>
      <CommentBody comment={root} post={post} testId="comment" />
      {replies.length > 0 ? (
        <ul className="mt-2 grid min-w-0 gap-2 border-l-2 border-slate-200 pl-3">
          {replies.map((reply) => (
            <li key={reply.id} className="min-w-0">
              <CommentBody comment={reply} post={post} testId="comment-reply" />
            </li>
          ))}
        </ul>
      ) : null}
      {resolve.error ? (
        <div className="mt-2">
          <ErrorNote error={resolve.error} testId="comment-resolve-error" />
        </div>
      ) : null}
      {replying ? (
        <ReplyForm post={post} thread={thread} onDone={() => setReplying(false)} />
      ) : (
        <div className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" variant="ghost" data-testid="comment-reply-open" onClick={() => setReplying(true)}>
            Reply
          </Button>
          {canResolve ? (
            root.resolved ? (
              <Button size="sm" variant="ghost" data-testid="comment-reopen" loading={resolve.isPending} onClick={() => resolve.mutate({ resolved: false })}>
                Reopen
              </Button>
            ) : (
              <Button size="sm" variant="ghost" data-testid="comment-resolve" loading={resolve.isPending} onClick={() => resolve.mutate({ resolved: true })}>
                Resolve
              </Button>
            )
          ) : null}
        </div>
      )}
    </li>
  );
}

function NewComment({ post }: { post: PostDetail }) {
  const id = useId();
  const toast = useToast();
  const [text, setText] = useState("");
  const [where, setWhere] = useState("post");
  const [tried, setTried] = useState(false);
  const send = useCommentMutation(post.id);
  const options = anchorOptions(post);
  const anchor = options.find((option) => option.value === where)?.anchor ?? { kind: "post" as const };
  const empty = text.trim().length === 0;
  return (
    <form
      data-testid="comment-form"
      className="grid min-w-0 gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (empty) return;
        send.mutate(
          { body: text.trim(), anchor },
          {
            onSuccess: () => {
              setText("");
              setTried(false);
              toast.show("Comment added", "success");
            },
          },
        );
      }}
    >
      <h3 className="text-sm font-semibold text-slate-900">Add a comment</h3>
      <div className="grid min-w-0 gap-2 sm:grid-cols-[minmax(0,14rem)_1fr]">
        <div className="min-w-0">
          <label htmlFor={`${id}-anchor`} className="mb-1 block text-xs font-medium text-slate-700">
            About
          </label>
          <Select id={`${id}-anchor`} data-testid="comment-anchor" value={where} disabled={send.isPending} onChange={(event) => setWhere(event.target.value)}>
            {options.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
        </div>
        <div className="min-w-0">
          <label htmlFor={`${id}-body`} className="mb-1 block text-xs font-medium text-slate-700">
            Comment
          </label>
          <TextArea
            id={`${id}-body`}
            data-testid="comment-input"
            rows={3}
            maxLength={COMMENT_MAX}
            value={text}
            disabled={send.isPending}
            aria-invalid={tried && empty}
            onChange={(event) => setText(event.target.value)}
          />
        </div>
      </div>
      {tried && empty ? (
        <p role="alert" className="text-xs text-rose-700" data-testid="comment-invalid">
          Write a comment first.
        </p>
      ) : null}
      {send.error ? <ErrorNote error={send.error} testId="comment-error" /> : null}
      <div>
        <Button type="submit" data-testid="comment-submit" loading={send.isPending}>
          Comment
        </Button>
      </div>
    </form>
  );
}

export function CommentThreads({ post, comments }: { post: PostDetail; comments: Comment[] }) {
  const { can } = useSession();
  const toggleId = useId();
  const [showResolved, setShowResolved] = useState(false);
  const threads = threadsOf(comments);
  const resolvedCount = threads.filter((thread) => thread.root.resolved).length;
  const shown = showResolved ? threads : threads.filter((thread) => !thread.root.resolved);

  return (
    <div className="grid min-w-0 gap-4" data-testid="comments-panel">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">Comments</h3>
        <label htmlFor={toggleId} className="flex items-center gap-2 text-sm text-slate-700">
          <input id={toggleId} type="checkbox" data-testid="comments-show-resolved" checked={showResolved} onChange={(event) => setShowResolved(event.target.checked)} />
          Show resolved ({resolvedCount})
        </label>
      </div>
      {shown.length === 0 ? (
        <p className="text-sm text-slate-600" data-testid="comments-empty">
          {threads.length === 0 ? "No comments yet." : "No open comments. Resolved ones are hidden."}
        </p>
      ) : (
        <ul className="grid min-w-0 gap-3" data-testid="comment-list">
          {shown.map((thread) => (
            <ThreadView key={thread.root.id} post={post} thread={thread} canResolve={can("editor")} />
          ))}
        </ul>
      )}
      <NewComment post={post} />
    </div>
  );
}
