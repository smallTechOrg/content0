// A230: what is already on the brand's pages, on the Calendar. "Published" chips (read from Zernio, or content0's
// own publication with its numbers) and "Scheduled in Zernio" chips (made outside content0, read-only), each
// opening a small detail.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api } from "../../api/client";
import type { Channel, ExternalScheduled, ItemDate, PropertyItem, PublishedEntry } from "../../api/types";
import { useMaking, useSession } from "../../app/session";
import { Button, Dialog, ErrorNote, Field, TextInput, useToast } from "../../ui";
import { channelName, linkButtonClass } from "../posts/shared";
import { safeHref } from "../properties/parts";
import { toLocalInput } from "../publish/api";
import { instantLabel } from "./model";

const GLYPH: Record<Channel, { text: string; className: string }> = {
  linkedin: { text: "in", className: "bg-[#0a66c2] text-white" },
  x: { text: "X", className: "bg-slate-900 text-white" },
  instagram: { text: "IG", className: "bg-pink-600 text-white" },
};

/** The channel as a small square mark (LinkedIn "in", X, IG). */
export function ChannelGlyph({ channel }: { channel: Channel }) {
  const glyph = GLYPH[channel];
  return (
    <span aria-hidden="true" className={`inline-flex h-4 min-w-4 shrink-0 items-center justify-center rounded-sm px-0.5 text-[9px] font-bold leading-none ${glyph.className}`}>
      {glyph.text}
    </span>
  );
}

const LABELS: [string, string, string][] = [
  ["impressions", "impression", "impressions"],
  ["reactions", "reaction", "reactions"],
  ["comments", "comment", "comments"],
  ["shares", "share", "shares"],
  ["clicks", "click", "clicks"],
  ["saves", "save", "saves"],
  ["follows", "follow", "follows"],
];

/** "39 impressions · 3 reactions"; only the keys asked for (all by default); "" when there are none. */
export function formatNumbers(numbers: Record<string, number> | undefined, only?: string[]): string {
  if (!numbers) return "";
  return LABELS.filter(([key]) => !only || only.includes(key))
    .filter(([key]) => typeof numbers[key] === "number")
    .map(([key, one, many]) => `${(numbers[key] as number).toLocaleString()} ${numbers[key] === 1 ? one : many}`)
    .join(" · ");
}

/** Short "39 impr · 3 react" for a chip. */
function shortNumbers(numbers: Record<string, number>): string {
  const parts: string[] = [];
  if (typeof numbers.impressions === "number") parts.push(`${numbers.impressions.toLocaleString()} impr`);
  if (typeof numbers.reactions === "number") parts.push(`${numbers.reactions.toLocaleString()} react`);
  return parts.join(" · ");
}

function firstLine(text: string): string {
  return (text.split("\n").find((line) => line.trim()) ?? "").trim() || "Post";
}

export function PublishedChip({ entry, compact, onOpen }: { entry: PublishedEntry; compact: boolean; onOpen: (entry: PublishedEntry) => void }) {
  const numbers = shortNumbers(entry.numbers);
  const label = `Published on ${channelName(entry.channel)} at ${entry.local_time}: ${firstLine(entry.text)}${numbers ? `, ${numbers}` : ""}${entry.date_unconfirmed ? ". Date not confirmed" : ""}${entry.missing ? ". Not found on the page when last checked" : ""}`;
  return (
    <button
      type="button"
      data-testid="calendar-published"
      data-unconfirmed={entry.date_unconfirmed ? "true" : "false"}
      data-entry-id={entry.id}
      data-own={entry.post_id ? "true" : "false"}
      data-missing={entry.missing ? "true" : "false"}
      data-date={entry.local_date}
      title={label}
      aria-label={label}
      onClick={() => onOpen(entry)}
      className={`block w-full min-w-0 rounded border px-1 py-0.5 text-left text-[11px] hover:ring-2 focus-visible:outline-2 ${
        entry.missing
          ? "border-dashed border-rose-300 bg-rose-50 text-rose-950 hover:ring-rose-300 focus-visible:outline-rose-600"
          : entry.date_unconfirmed
          ? "border-dashed border-amber-400 bg-amber-50 text-amber-950 hover:ring-amber-300 focus-visible:outline-amber-600"
          : "border-emerald-300 bg-emerald-50 text-emerald-950 hover:ring-emerald-300 focus-visible:outline-emerald-600"
      }`}
    >
      <span className="flex min-w-0 items-center gap-1">
        <ChannelGlyph channel={entry.channel} />
        <span className={`${compact ? "hidden md:inline" : "inline"} shrink-0 font-semibold`}>{entry.missing ? "Not found" : entry.date_unconfirmed ? "Date?" : "Published"}</span>
        <span className={`${compact ? "hidden lg:inline" : "inline"} min-w-0 truncate`}>{firstLine(entry.text)}</span>
      </span>
      {numbers ? (
        <span className={`${compact ? "hidden lg:block" : "block"} truncate text-[10px] ${entry.date_unconfirmed ? "text-amber-900" : "text-emerald-800"}`} data-testid="calendar-published-numbers">
          {numbers}
        </span>
      ) : null}
    </button>
  );
}

export function ExternalScheduledChip({ entry, compact, onOpen }: { entry: ExternalScheduled; compact: boolean; onOpen: (entry: ExternalScheduled) => void }) {
  const label = `Scheduled in Zernio for ${channelName(entry.channel)} at ${entry.local_time}: ${firstLine(entry.text)}`;
  return (
    <button
      type="button"
      data-testid="calendar-scheduled-external"
      data-entry-id={entry.id}
      data-date={entry.local_date}
      title={label}
      aria-label={label}
      onClick={() => onOpen(entry)}
      className="block w-full min-w-0 rounded border border-dashed border-slate-400 bg-slate-50 px-1 py-0.5 text-left text-[11px] text-slate-800 hover:ring-2 hover:ring-slate-300 focus-visible:outline-2 focus-visible:outline-slate-600"
    >
      <span className="flex min-w-0 items-center gap-1">
        <ChannelGlyph channel={entry.channel} />
        <span className={`${compact ? "hidden md:inline" : "inline"} shrink-0 font-semibold`}>Scheduled in Zernio</span>
        <span className={`${compact ? "hidden sm:inline" : "inline"} shrink-0`}>{entry.local_time}</span>
        <span className={`${compact ? "hidden lg:inline" : "inline"} min-w-0 truncate`}>{firstLine(entry.text)}</span>
      </span>
    </button>
  );
}

/** The day a post really went out, by hand, while LinkedIn's own date is not known (A239). */
function SetDate({ propertyId, itemId, current, onDone }: { propertyId: string; itemId: string; current: string; onDone: () => void }) {
  const toast = useToast();
  const client = useQueryClient();
  const [at, setAt] = useState(() => toLocalInput(new Date(current)));
  const date = new Date(at);
  const valid = at !== "" && !Number.isNaN(date.getTime());
  const future = valid && date.getTime() > Date.now();
  const save = useMutation({
    mutationFn: () => api.patch<PropertyItem>(`/properties/${encodeURIComponent(propertyId)}/items/${encodeURIComponent(itemId)}`, { published_at: date.toISOString() } satisfies ItemDate),
    onSuccess: () => {
      toast.show("Date set", "success");
      void client.invalidateQueries({ queryKey: ["calendar"] });
      void client.invalidateQueries({ queryKey: ["properties"] });
      onDone();
    },
  });
  return (
    <form
      className="grid min-w-0 gap-2 rounded-md border border-slate-200 p-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid && !future) save.mutate();
      }}
    >
      <Field label="When it really went out (your local time)" error={future ? "It is already out, so this cannot be in the future." : undefined}>
        {(id) => <TextInput id={id} type="datetime-local" data-testid="published-date" value={at} onChange={(event) => setAt(event.target.value)} className="sm:max-w-xs" />}
      </Field>
      {save.error ? <ErrorNote error={save.error} testId="published-date-error" /> : null}
      <Button type="submit" size="sm" className="justify-self-start" data-testid="published-date-save" loading={save.isPending} disabled={!valid || future}>
        Set the date
      </Button>
    </form>
  );
}

/** Full text, every number, "Open on LinkedIn", and "Make a new post from this" (Properties › Repurpose). */
export function PublishedDialog({ entry, brandId, timeZone, onClose }: { entry: PublishedEntry; brandId: string; timeZone: string; onClose: () => void }) {
  const { can } = useSession();
  const making = useMaking();
  const canReuse = can("editor") && making;
  const href = safeHref(entry.url);
  const numbers = formatNumbers(entry.numbers);
  const reuse = entry.property_id && entry.item_id ? `/properties?brand=${encodeURIComponent(brandId)}&property=${encodeURIComponent(entry.property_id)}&item=${encodeURIComponent(entry.item_id)}` : null;
  return (
    <Dialog
      open
      title={`Published on ${channelName(entry.channel)}`}
      onClose={onClose}
      testId="published-dialog"
      footer={
        <div className="flex flex-wrap items-center justify-end gap-2">
          {href ? (
            <a href={href} target="_blank" rel="noopener noreferrer" className={linkButtonClass("secondary")} data-testid="published-open">
              Open on {channelName(entry.channel)}
            </a>
          ) : null}
          {entry.post_id ? (
            <Link to={`/posts/${entry.post_id}`} className={linkButtonClass("primary")} data-testid="published-post">
              Open the post
            </Link>
          ) : reuse && canReuse ? (
            <Link to={reuse} className={linkButtonClass("primary")} data-testid="published-reuse">
              Make a new post from this
            </Link>
          ) : null}
        </div>
      }
    >
      <div className="grid min-w-0 gap-2 text-sm">
        <p className="flex min-w-0 flex-wrap items-center gap-1.5 text-xs text-slate-600">
          <ChannelGlyph channel={entry.channel} />
          <span>{instantLabel(entry.published_at, timeZone)}</span>
          <span>· {entry.post_id ? "made in content0" : "read from Zernio"}</span>
        </p>
        {entry.date_unconfirmed ? (
          <p className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs text-amber-950" data-testid="published-date-unconfirmed">
            This is the day the post was created on LinkedIn. If it was scheduled there, it went live later. Importing your LinkedIn page export on
            Properties sets the right date.
          </p>
        ) : null}
        {entry.date_unconfirmed && entry.property_id && entry.item_id && can("editor") ? (
          <SetDate key={entry.id} propertyId={entry.property_id} itemId={entry.item_id} current={entry.published_at} onDone={onClose} />
        ) : null}
        {entry.missing ? (
          <p className="rounded-md border border-rose-200 bg-rose-50 p-2 text-xs text-rose-950" data-testid="published-missing">
            This post was not on the page when it was last read. If you deleted it there, open the post and mark it as deleted.
          </p>
        ) : null}
        <p className="font-medium text-slate-800" data-testid="published-numbers">
          {numbers || "No numbers yet."}
        </p>
        <p className="max-h-72 min-w-0 overflow-y-auto whitespace-pre-wrap break-words text-slate-800" data-testid="published-text">
          {entry.text || "No text."}
        </p>
        {reuse && canReuse && !entry.post_id ? <p className="text-xs text-slate-500">“Make a new post from this” opens it in Properties, where Repurpose turns it into new post ideas.</p> : null}
      </div>
    </Dialog>
  );
}

export function ExternalScheduledDialog({ entry, timeZone, onClose }: { entry: ExternalScheduled; timeZone: string; onClose: () => void }) {
  return (
    <Dialog open title="Scheduled in Zernio" onClose={onClose} testId="scheduled-external-dialog">
      <div className="grid min-w-0 gap-2 text-sm">
        <p className="flex min-w-0 flex-wrap items-center gap-1.5 text-xs text-slate-600">
          <ChannelGlyph channel={entry.channel} />
          <span>{instantLabel(entry.scheduled_for, timeZone)}</span>
          <span>· {channelName(entry.channel)}</span>
        </p>
        <p className="max-h-72 min-w-0 overflow-y-auto whitespace-pre-wrap break-words text-slate-800" data-testid="scheduled-external-text">
          {entry.text || "No text."}
        </p>
        <p className="text-xs text-slate-500">Scheduled outside content0, in Zernio. Change or cancel it in Zernio; it updates here at the next “Read from Zernio”.</p>
      </div>
    </Dialog>
  );
}
