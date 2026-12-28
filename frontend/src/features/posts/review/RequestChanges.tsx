// "Request changes" (admin, post in review): an inline form with a required comment and where it points.
// Validation is inline; there is no blocking dialog.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { api } from "../../../api/client";
import type { PostDetail, RequestChanges as RequestChangesBody } from "../../../api/types";
import { keys } from "../../../app/query";
import { Button, ErrorNote, Select, TextArea, useToast } from "../../../ui";
import { COMMENT_MAX, REQUEST_CHANGES_MIN, reviewKeys } from "../../review/keys";
import { anchorOptions } from "./anchors";

export function RequestChanges({ post, onChanged }: { post: PostDetail; onChanged: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [where, setWhere] = useState("post");
  const [tried, setTried] = useState(false);
  const options = anchorOptions(post);
  const anchor = options.find((option) => option.value === where)?.anchor ?? { kind: "post" as const };
  const trimmed = text.trim();
  const tooShort = trimmed.length < REQUEST_CHANGES_MIN;

  const send = useMutation({
    mutationFn: (body: RequestChangesBody) => api.post<PostDetail>(`/review/posts/${encodeURIComponent(post.id)}/request-changes`, body),
    onSuccess: (detail) => {
      client.setQueryData(keys.post(post.id), detail);
      void client.invalidateQueries({ queryKey: reviewKeys.comments(post.id) });
      void client.invalidateQueries({ queryKey: reviewKeys.queueAll });
      void client.invalidateQueries({ queryKey: keys.posts() });
      void client.invalidateQueries({ queryKey: keys.postRevisions(post.id) });
      setOpen(false);
      setText("");
      setTried(false);
      toast.show("Changes requested", "success");
      onChanged();
    },
  });

  if (!open) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="secondary"
          data-testid="request-changes"
          disabled={post.working}
          onClick={() => {
            send.reset();
            setOpen(true);
          }}
        >
          Request changes
        </Button>
        {post.working ? <span className="text-xs text-slate-500">Possible once the agent has finished.</span> : null}
      </div>
    );
  }

  const submit = () => {
    setTried(true);
    if (tooShort || trimmed.length > COMMENT_MAX) return;
    send.mutate({ comment: trimmed, anchor });
  };

  return (
    <form
      data-testid="request-changes-form"
      className="grid min-w-0 gap-2 rounded-md border border-amber-200 bg-amber-50/50 p-3"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <h3 className="text-sm font-semibold text-slate-900">Request changes</h3>
      <label htmlFor={`${id}-comment`} className="text-sm font-medium text-slate-800">
        What should change?
      </label>
      <TextArea
        id={`${id}-comment`}
        data-testid="request-changes-comment"
        rows={3}
        maxLength={COMMENT_MAX}
        value={text}
        disabled={send.isPending}
        autoFocus
        aria-invalid={tried && tooShort}
        onChange={(event) => setText(event.target.value)}
      />
      {tried && tooShort ? (
        <p role="alert" data-testid="request-changes-invalid" className="text-xs text-rose-700">
          Say what should change (at least {REQUEST_CHANGES_MIN} characters).
        </p>
      ) : (
        <p className="text-xs text-slate-500">
          At least {REQUEST_CHANGES_MIN} characters. The author is notified and the comment stays on the post.
        </p>
      )}
      <label htmlFor={`${id}-anchor`} className="text-sm font-medium text-slate-800">
        About
      </label>
      <Select id={`${id}-anchor`} data-testid="request-changes-anchor" value={where} disabled={send.isPending} onChange={(event) => setWhere(event.target.value)}>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </Select>
      {send.error ? <ErrorNote error={send.error} testId="request-changes-error" /> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" data-testid="request-changes-submit" loading={send.isPending}>
          Send the request
        </Button>
        <Button
          variant="secondary"
          data-testid="request-changes-cancel"
          disabled={send.isPending}
          onClick={() => {
            setOpen(false);
            setTried(false);
          }}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}
