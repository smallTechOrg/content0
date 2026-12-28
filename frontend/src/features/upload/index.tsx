// /upload: a post made elsewhere (Claude, Canva, anywhere) goes in as files plus a caption, then through review,
// approval and the ready-to-post pack like any post (P4-U). ?slot=<id> ties it to a calendar slot; ?date and
// ?channel (set by the calendar) let the page name the slot without another request.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { api } from "../../api/client";
import type { Channel, SlotList } from "../../api/types";
import { keys } from "../../app/query";
import { useBrands, useSession } from "../../app/session";
import { Button, EmptyState, ErrorNote, Field, TextArea, TextInput } from "../../ui";
import { ALL_CHANNELS, channelName, linkButtonClass, Loading } from "../posts/shared";
import { describeFiles, UPLOAD_ACCEPT, uploadPost } from "./api";

const CHOICE = "flex min-h-9 cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-sm";
const DEFAULT_LIMITS: Record<Channel, number> = { linkedin: 3000, x: 280, instagram: 2200 };

function isChannel(value: string | null): value is Channel {
  return value !== null && (ALL_CHANNELS as string[]).includes(value);
}

function sizeLabel(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** The slot named by ?slot, read from that day's slots when ?date is given. */
function useSlotLabel(brandId: string, slotId: string, date: string, channel: Channel | null): string | null {
  const slots = useQuery({
    queryKey: ["calendar", "slots", brandId, date, date],
    queryFn: () => api.get<SlotList>("/calendar/slots", { brand_id: brandId, from: date, to: date }),
    enabled: Boolean(brandId && slotId && /^\d{4}-\d{2}-\d{2}$/.test(date)),
  });
  if (!slotId) return null;
  const slot = slots.data?.items.find((item) => item.id === slotId);
  if (slot) return `${slot.local_date} ${slot.local_time} · ${channelName(slot.channel)}`;
  const parts = [date, channel ? channelName(channel) : ""].filter(Boolean);
  return parts.length > 0 ? parts.join(" · ") : null;
}

/** `embedded`: inside "Add post", which has its own title. */
export function UploadForm({ embedded = false }: { embedded?: boolean }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [params] = useSearchParams();
  const { session, can } = useSession();
  const { brands, current, loading, error: brandsError, refetch } = useBrands();

  const slotId = params.get("slot") ?? "";
  const slotDate = params.get("date") ?? "";
  const slotChannelParam = params.get("channel");
  const slotChannel = isChannel(slotChannelParam) ? slotChannelParam : null;

  const [files, setFiles] = useState<File[]>([]);
  const [caption, setCaption] = useState("");
  const [channels, setChannels] = useState<Channel[]>(slotId ? (slotChannel ? [slotChannel] : []) : ["linkedin"]);
  // without a slot, ?date is the day picked on the Calendar: a time is filled in, to change or clear
  const [when, setWhen] = useState(!slotId && /^\d{4}-\d{2}-\d{2}$/.test(slotDate) ? `${slotDate}T10:00` : "");
  const [title, setTitle] = useState("");
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const brand = current && current.version !== null ? current : (brands.find((item) => item.version !== null) ?? null);
  const slotLabel = useSlotLabel(brand?.id ?? "", slotId, slotDate, slotChannel);

  // the slot's channel arrives with the URL: follow it if the URL changes while the page is open
  useEffect(() => {
    if (slotId && slotChannel) setChannels([slotChannel]);
  }, [slotId, slotChannel]);

  const upload = useMutation({
    mutationFn: uploadPost,
    onSuccess: (post) => {
      client.setQueryData(keys.post(post.id), post);
      void client.invalidateQueries({ queryKey: keys.posts() });
      void client.invalidateQueries({ queryKey: ["calendar"] });
      navigate(`/posts/${post.id}`);
    },
  });

  if (loading) return <Loading />;
  if (brandsError) return <ErrorNote error={brandsError} onRetry={() => void refetch()} />;
  if (!brand) {
    return (
      <EmptyState
        testId="upload-no-brand"
        title="Set up a brand first"
        text="An uploaded post belongs to a brand. Set one up, then come back."
        action={
          <Link to="/setup" className={linkButtonClass("primary")}>
            Set up a brand
          </Link>
        }
      />
    );
  }
  if (!can("editor")) {
    return <EmptyState testId="upload-forbidden" title="You can look, not upload" text="Uploading a post needs the editor role. Ask an admin of your workspace." />;
  }

  const { label, problem } = describeFiles(files);
  const limits = new Map((session?.channels ?? []).map((info) => [info.key, info.caption_limit]));
  const ordered = ALL_CHANNELS.filter((channel) => channels.includes(channel));
  const channelsOk = ordered.length > 0 || Boolean(slotId);
  const whenDate = when ? new Date(when) : null;
  const whenOk = !whenDate || !Number.isNaN(whenDate.getTime());
  const busy = upload.isPending;
  const ready = files.length > 0 && !problem && channelsOk && whenOk && !busy;

  const addFiles = (list: FileList | null) => {
    if (!list || list.length === 0) return;
    const added = Array.from(list);
    setFiles((value) => [...value, ...added]);
    upload.reset();
  };

  const submit = () => {
    if (!ready) return;
    upload.mutate({
      brandId: brand.id,
      files,
      caption,
      channels: ordered,
      title: title.trim() || undefined,
      publishAt: whenDate ? whenDate.toISOString() : undefined,
      slotId: slotId || undefined,
    });
  };

  return (
    <div className={embedded ? "w-full min-w-0 max-w-3xl" : "mx-auto w-full min-w-0 max-w-3xl"}>
      {embedded ? null : <h1 className="text-xl font-semibold text-slate-900">Upload a post</h1>}
      <p className="mt-1 text-sm text-slate-600">
        Made it in Claude, Canva or anywhere else? Upload the finished files and caption, then approve and schedule it on the next screen.
      </p>
      {slotId ? (
        <p className="mt-2 rounded-md bg-indigo-50 px-3 py-2 text-sm text-indigo-900" data-testid="upload-slot">
          {slotLabel ? `For the calendar slot on ${slotLabel}` : "For a calendar slot"}
        </p>
      ) : null}

      <form
        data-testid="upload-form"
        className="mt-5 grid min-w-0 gap-4"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <div className="min-w-0">
          <p className="mb-1 block text-sm font-medium text-slate-800">Files</p>
          <div
            data-testid="upload-drop"
            role="button"
            tabIndex={0}
            aria-label="Choose files to upload"
            onClick={() => input.current?.click()}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                input.current?.click();
              }
            }}
            onDragOver={(event) => {
              if (!event.dataTransfer.types.includes("Files")) return;
              event.preventDefault();
              event.dataTransfer.dropEffect = "copy";
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              setDragging(false);
              if (event.dataTransfer.files.length === 0) return;
              event.preventDefault();
              addFiles(event.dataTransfer.files);
            }}
            className={`flex min-h-28 cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed p-4 text-center text-sm ${dragging ? "border-indigo-500 bg-indigo-50" : "border-slate-300 bg-white hover:border-slate-400"}`}
          >
            <span className="font-medium text-slate-800">Drop files here or choose them</span>
            <span className="text-xs text-slate-500">PNG, JPEG or WebP images (1 to 10), one PDF, or one MP4 video</span>
          </div>
          <input
            ref={input}
            type="file"
            multiple
            accept={UPLOAD_ACCEPT}
            data-testid="upload-files"
            className="sr-only"
            tabIndex={-1}
            disabled={busy}
            onChange={(event) => {
              addFiles(event.target.files);
              event.target.value = "";
            }}
          />
          {files.length > 0 ? (
            <ul className="mt-2 grid min-w-0 gap-1">
              {files.map((file, index) => (
                <li key={`${file.name}-${index}`} data-testid="upload-file-item" className="flex min-w-0 items-center gap-2 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm">
                  <span className="min-w-0 flex-1 truncate text-slate-800">{file.name}</span>
                  <span className="shrink-0 text-xs text-slate-500">{sizeLabel(file.size)}</span>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Remove ${file.name}`}
                    data-testid="upload-file-remove"
                    disabled={busy}
                    onClick={() => {
                      setFiles((value) => value.filter((_, at) => at !== index));
                      upload.reset();
                    }}
                  >
                    Remove
                  </Button>
                </li>
              ))}
            </ul>
          ) : null}
          {label ? (
            <p className="mt-1 text-sm font-medium text-slate-800" data-testid="upload-kind">
              {label}
            </p>
          ) : null}
          {problem ? (
            <p className="mt-1 text-sm text-rose-700" role="alert" data-testid="upload-problem">
              {problem}
            </p>
          ) : null}
        </div>

        <Field label="Caption" hint={ordered.map((channel) => `${channelName(channel)}: ${caption.length} / ${limits.get(channel) ?? DEFAULT_LIMITS[channel]}`).join(" · ") || `${caption.length} characters`}>
          {(id) => <TextArea id={id} rows={6} data-testid="upload-caption" value={caption} disabled={busy} placeholder="The caption to post with it. Used for every channel; you can change each one later." onChange={(event) => setCaption(event.target.value)} />}
        </Field>
        {ordered.some((channel) => caption.length > (limits.get(channel) ?? DEFAULT_LIMITS[channel])) ? (
          <p className="-mt-3 text-xs text-amber-800" data-testid="upload-caption-long">
            The caption is longer than {ordered.filter((channel) => caption.length > (limits.get(channel) ?? DEFAULT_LIMITS[channel])).map(channelName).join(" and ")} allows. You can shorten it per channel on the post.
          </p>
        ) : null}

        <fieldset className="min-w-0" disabled={busy}>
          <legend className="mb-1 block text-sm font-medium text-slate-800">Channels</legend>
          <div className="flex flex-wrap gap-2">
            {ALL_CHANNELS.map((channel) => {
              const on = channels.includes(channel);
              return (
                <label key={channel} className={`${CHOICE} ${on ? "border-indigo-600 bg-indigo-50" : "border-slate-300 bg-white"}`}>
                  <input
                    type="checkbox"
                    data-testid={`upload-channel-${channel}`}
                    checked={on}
                    onChange={(event) => setChannels((value) => (event.target.checked ? [...value, channel] : value.filter((item) => item !== channel)))}
                  />
                  {channelName(channel)}
                </label>
              );
            })}
          </div>
          {slotId && ordered.length === 0 ? <p className="mt-1 text-xs text-slate-500">None chosen: the slot's channel is used.</p> : null}
        </fieldset>

        <Field label="When to post (optional)" error={whenOk ? undefined : "This is not a date and time."}>
          {(id) => <TextInput id={id} type="datetime-local" data-testid="upload-when" value={when} disabled={busy} className="sm:max-w-xs" onChange={(event) => setWhen(event.target.value)} />}
        </Field>

        <details className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
          <summary className="cursor-pointer text-sm font-medium text-slate-800">More options</summary>
          <div className="mt-4 grid min-w-0 gap-4">
            <Field label="Title (optional)" hint={`Shown in your library. ${brands.length > 1 ? `Uploads to ${brand.name}.` : ""}`}>
              {(id) => <TextInput id={id} data-testid="upload-title" value={title} maxLength={300} disabled={busy} onChange={(event) => setTitle(event.target.value)} />}
            </Field>
          </div>
        </details>

        {upload.error ? <ErrorNote error={upload.error} testId="upload-error" /> : null}

        <div>
          <Button type="submit" data-testid="upload-submit" loading={busy} disabled={!ready}>
            Upload post
          </Button>
        </div>
      </form>
    </div>
  );
}

export default function UploadPage() {
  return <UploadForm />;
}
