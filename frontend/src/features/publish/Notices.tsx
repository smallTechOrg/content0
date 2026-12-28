// What the post itself does not show (A237): an earlier version that is still on Zernio's schedule, or one that went
// out while the post was being changed.
import { useMutation } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { Channel, PostDetail, PublishingState } from "../../api/types";
import { Button, ErrorNote, useToast } from "../../ui";
import { channelName } from "../posts/shared";
import { usePublishing, useRefreshPublishing } from "./api";

/** When content0 cannot reach the Zernio account that holds the post, the person deletes it there and says so. */
export function RemovedInZernio({ postId, channel }: { postId: string; channel: Channel }) {
  const toast = useToast();
  const refresh = useRefreshPublishing();
  const confirm = useMutation({
    mutationFn: () => api.post<PublishingState>(`/posts/${encodeURIComponent(postId)}/publications/${channel}/removed`),
    onSuccess: () => toast.show("Noted: Zernio does not hold it any more", "success"),
    onSettled: () => refresh(postId),
  });
  return (
    <div className="grid min-w-0 justify-items-start gap-1">
      <Button size="sm" variant="secondary" data-testid={`publication-removed-${channel}`} loading={confirm.isPending} onClick={() => confirm.mutate()}>
        I deleted it in Zernio
      </Button>
      {confirm.error ? <ErrorNote error={confirm.error} testId={`publication-removed-error-${channel}`} /> : null}
    </div>
  );
}

export function PublicationNotices({ post, canEdit }: { post: PostDetail; canEdit: boolean }) {
  const notices = usePublishing(post.id, true).data?.notices ?? [];
  if (notices.length === 0) return null;
  return (
    <div role="alert" data-testid="publication-notices" className="grid min-w-0 gap-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
      {notices.map((notice) => (
        <div key={notice.channel} className="grid min-w-0 gap-2">
          <p className="min-w-0 break-words">
            <span className="font-semibold">{channelName(notice.channel)}:</span> {notice.message}{" "}
            {notice.url ? (
              <a href={notice.url} target="_blank" rel="noopener noreferrer" className="font-medium text-indigo-700 hover:underline">
                See the post
              </a>
            ) : null}
          </p>
          {notice.removable && canEdit ? <RemovedInZernio postId={post.id} channel={notice.channel} /> : null}
        </div>
      ))}
    </div>
  );
}
