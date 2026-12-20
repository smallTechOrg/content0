// The ready-to-post pack: per chosen channel the caption, hashtags, files and notes, with copy and download.
// Locked until the post is approved (the pack route is not called before that).
import { useQuery } from "@tanstack/react-query";

import { api, downloadUrl } from "../../../api/client";
import type { ChannelPack, PackFile, PostDetail, PostPack } from "../../../api/types";
import { keys } from "../../../app/query";
import { Badge, Button, ErrorNote } from "../../../ui";
import { CopyFallback, formatWhen, linkButtonClass, Loading, Section, useCopy } from "../shared";

const LOCKED = "Approve this post to get its ready-to-post pack.";
const ROLES: Record<PackFile["role"], string> = { image: "Image", slide: "Slide", document: "PDF document", video: "Video (MP4)", gif: "Animated GIF" };

function ChannelBlock({ pack }: { pack: ChannelPack }) {
  const { copy, fallback, clear } = useCopy();
  const over = pack.chars > pack.limit;
  return (
    <article data-testid={`pack-channel-${pack.channel}`} className="grid min-w-0 gap-3 rounded-md border border-slate-200 p-3 sm:p-4">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{pack.label}</h3>
        <span className="text-xs text-slate-500">
          {pack.width} × {pack.height} px
        </span>
      </div>

      <div className="min-w-0">
        <p data-testid="pack-caption" className="whitespace-pre-wrap break-words rounded-md bg-slate-50 p-3 text-sm text-slate-900">
          {pack.caption}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <Button size="sm" data-testid="pack-copy-caption" onClick={() => copy(pack.caption, "Caption copied")}>
            Copy caption
          </Button>
          <span data-testid="pack-caption-count" data-over={over} className={`text-xs ${over ? "font-semibold text-rose-700" : "text-slate-500"}`}>
            {pack.chars} / {pack.limit} characters
          </span>
        </div>
      </div>

      <div className="min-w-0" data-testid="pack-hashtags">
        {pack.hashtags.length === 0 ? (
          <p className="text-sm text-slate-600">No hashtags in this caption</p>
        ) : (
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            {pack.hashtags.map((tag) => (
              <Badge key={tag} tone="info" data-testid="pack-hashtag" className="max-w-full break-all">
                {tag}
              </Badge>
            ))}
            <Button size="sm" variant="secondary" data-testid="pack-copy-hashtags" onClick={() => copy(pack.hashtags.join(" "), "Hashtags copied")}>
              Copy hashtags
            </Button>
          </div>
        )}
      </div>
      <CopyFallback text={fallback} onClose={clear} />

      <ul className="grid min-w-0 gap-2" data-testid="pack-files">
        {pack.files.map((item) => {
          const picture = item.role === "image" || item.role === "slide";
          const width = item.file.width ?? pack.width;
          const height = item.file.height ?? pack.height;
          return (
            <li key={`${item.index}-${item.name}`} data-testid="pack-file" data-role={item.role} className="flex min-w-0 items-center gap-3 rounded-md border border-slate-200 p-2">
              <span className="w-5 shrink-0 text-center text-xs font-semibold text-slate-500">{item.index}</span>
              {picture ? (
                <img src={item.file.url} alt="" loading="lazy" data-testid="pack-file-thumb" className="h-12 w-12 shrink-0 rounded border border-slate-200 bg-slate-100 object-contain" />
              ) : (
                <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded border border-slate-200 bg-slate-100 text-[10px] font-semibold uppercase text-slate-600">
                  {item.role === "document" ? "PDF" : item.role === "video" ? "MP4" : "GIF"}
                </span>
              )}
              <div className="min-w-0 flex-1">
                <p className="break-all text-sm font-medium text-slate-900" data-testid="pack-file-name">
                  {item.name}
                </p>
                <p className="text-xs text-slate-500">
                  {ROLES[item.role] ?? item.role} · {width} × {height} px
                </p>
              </div>
              <a href={downloadUrl(item.file.url)} download={item.name} data-testid="pack-file-download" className={`${linkButtonClass()} shrink-0`}>
                Download
              </a>
            </li>
          );
        })}
      </ul>

      {pack.notes.length > 0 ? (
        <ul className="grid gap-1">
          {pack.notes.map((note, index) => (
            <li key={index} data-testid="pack-note" className="break-words rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-sm text-amber-900">
              {note}
            </li>
          ))}
        </ul>
      ) : null}

      <div>
        <a href={pack.zip_url} download data-testid="pack-download-zip" className={linkButtonClass()}>
          Download {pack.label} pack
        </a>
      </div>
    </article>
  );
}

function PublishedStub() {
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
      <Button variant="secondary" disabled data-testid="pack-mark-published-stub" title="Coming in phase 4">
        Mark as published
      </Button>
      <span className="text-xs text-slate-500" data-testid="pack-mark-published-label">
        Coming in phase 4
      </span>
    </div>
  );
}

export function PackPanel({ post }: { post: PostDetail }) {
  const approved = post.status === "approved";
  const query = useQuery({
    queryKey: keys.postPack(post.id, post.revision, post.status),
    queryFn: () => api.get<PostPack>(`/posts/${post.id}/pack`),
    enabled: approved && !post.working,
  });
  const pack = query.data;

  return (
    <Section title="Ready-to-post pack" testId="pack-panel" note={approved && pack ? `Approved ${formatWhen(pack.approved_at)} by ${pack.approved_by}` : undefined}>
      <div className="grid min-w-0 gap-4">
        {!approved ? (
          <p data-testid="pack-locked" className="rounded-md bg-slate-50 p-3 text-sm text-slate-700">
            {LOCKED}
          </p>
        ) : post.working ? (
          <p data-testid="pack-waiting" className="rounded-md bg-slate-50 p-3 text-sm text-slate-700">
            The pack is available again when the agent has finished working on this post.
          </p>
        ) : query.isPending ? (
          <Loading label="Building the pack…" />
        ) : query.error ? (
          <ErrorNote error={query.error} onRetry={() => void query.refetch()} testId="pack-error" />
        ) : pack ? (
          <>
            {pack.channels.map((channel) => (
              <ChannelBlock key={channel.channel} pack={channel} />
            ))}
            <div>
              <a href={pack.zip_url} download data-testid="pack-download-all" className={linkButtonClass("primary")}>
                Download the whole pack
              </a>
            </div>
          </>
        ) : null}
        <PublishedStub />
      </div>
    </Section>
  );
}
