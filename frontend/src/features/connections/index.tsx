// Connections (/connections; P3-C, A232): Figma (a token pasted here, or lent by Zer0), Google (lent by Zer0) and
// the posting service. Upload and paste never need a connection.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, describeError } from "../../api/client";
import type { Channel, ChannelAccount, ChannelAccountUpdate, ConnState, PostingMode } from "../../api/types";
import { keys } from "../../app/query";
import { useBrands, useMaking, useSession } from "../../app/session";
import { Badge, Button, ErrorNote, Select, TextInput, useToast } from "../../ui";
import { channelName, Loading } from "../posts/shared";
import { FigmaCard } from "../figma/ConnectFigma";
import { PostingServiceCard } from "./PostingService";

type Row = { key: "google"; name: string; usedFor: string };

const ROWS: Row[] = [
  {
    key: "google",
    name: "Google Drive and Docs",
    usedFor: "Used to import a brand from a Google Doc or Drive folder, and to refresh it when the document changes.",
  },
];

const STATE_LABEL: Record<ConnState["state"], string> = {
  connected: "Connected",
  not_connected: "Not connected",
  unavailable: "Unavailable",
};

function ConnectionRow({ row, state }: { row: Row; state: ConnState | undefined }) {
  const value = state?.state ?? "not_connected";
  const connected = value === "connected";
  return (
    <li data-testid={`connection-${row.key}`} data-state={value} className="flex flex-wrap items-start justify-between gap-3 px-4 py-4">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-slate-900">{row.name}</p>
        <p className="text-sm text-slate-600">{row.usedFor}</p>
        {state?.reason ? (
          <p data-testid={`connection-${row.key}-reason`} className="mt-1 text-sm text-slate-700">
            {state.reason}
          </p>
        ) : null}
      </div>
      <div className="flex shrink-0 flex-col items-end gap-2">
        <Badge tone={connected ? "success" : value === "unavailable" ? "warning" : "neutral"}>{STATE_LABEL[value]}</Badge>
        {!connected && state?.action_url ? (
          <a
            href={state.action_url}
            target="_blank"
            rel="noopener noreferrer"
            data-testid={`connection-${row.key}-action`}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium text-indigo-700 hover:bg-slate-50"
          >
            Connect in Zer0
          </a>
        ) : null}
      </div>
    </li>
  );
}

// --- publishing (phase 4): not connected is the normal, calm state ------------------------------------------

type PublishingRow = { key: "publisher" | "performance"; name: string; usedFor: string; calm: string };

const PUBLISHING_ROWS: PublishingRow[] = [
  {
    key: "publisher",
    name: "Publisher",
    usedFor: "Posts approved posts for you at their scheduled time.",
    calm: "You post by hand from the ready-to-post pack, then paste the live link.",
  },
  {
    key: "performance",
    name: "Metrics source",
    usedFor: "Brings in the numbers of published posts.",
    calm: "You type the numbers in on the post page or paste a CSV on Performance.",
  },
];

function PublishingRowView({ row, state }: { row: PublishingRow; state: ConnState | undefined }) {
  const value = state?.state ?? "not_connected";
  return (
    <li data-testid={`conn-${row.key}`} data-state={value} className="flex flex-wrap items-start justify-between gap-3 px-4 py-4">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-slate-900">{row.name}</p>
        <p className="text-sm text-slate-600">{row.usedFor}</p>
        <p data-testid={`conn-${row.key}-reason`} className="mt-1 text-sm text-slate-700">
          {state?.reason || (value === "connected" ? "" : row.calm)}
        </p>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-2">
        <Badge tone={value === "connected" ? "success" : "neutral"}>{STATE_LABEL[value]}</Badge>
        {value !== "connected" && state?.action_url ? (
          <a
            href={state.action_url}
            target="_blank"
            rel="noopener noreferrer"
            data-testid={`conn-${row.key}-connect`}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium text-indigo-700 hover:bg-slate-50"
          >
            Connect in Zer0
          </a>
        ) : null}
      </div>
    </li>
  );
}

const MODES: { value: PostingMode; label: string }[] = [
  { value: "by_hand", label: "By hand" },
  { value: "publisher", label: "Through the publisher" },
];

function AccountRow({ brandId, account, publisherOn }: { brandId: string; account: ChannelAccount; publisherOn: boolean }) {
  const client = useQueryClient();
  const toast = useToast();
  const [handle, setHandle] = useState(account.handle);
  const [pageUrl, setPageUrl] = useState(account.page_url);
  const [mode, setMode] = useState<PostingMode>(account.mode);
  const channel: Channel = account.channel;
  // Through Zernio: a channel posts through the publisher once its account is picked (Posting service above).
  // Without Zernio, the LinkedIn page publisher posts to LinkedIn pages only.
  const viaService = Boolean(account.account_id);
  const publisherHere = viaService || (publisherOn && channel === "linkedin");
  const publisherNote = publisherHere ? "" : publisherOn ? " (pick its account under Posting service)" : " (not connected)";
  const save = useMutation({
    mutationFn: (body: ChannelAccountUpdate) => api.put<ChannelAccount[]>(`/brands/${encodeURIComponent(brandId)}/channel-accounts/${channel}`, body),
    onSuccess: (accounts) => {
      client.setQueryData(keys.channelAccounts(brandId), accounts);
      toast.show(`${channelName(channel)} saved`, "success");
    },
  });
  const changed = handle !== account.handle || pageUrl !== account.page_url || mode !== account.mode;
  const error = save.error ? describeError(save.error) : null;
  return (
    <li data-testid={`conn-account-${channel}`} className="grid min-w-0 gap-2 px-4 py-4">
      <p className="min-w-0 break-words text-sm font-medium text-slate-900">
        {channelName(channel)}
        {viaService ? <span className="font-normal text-slate-600"> · through Zernio{account.account_name ? ` (${account.account_name})` : ""}</span> : null}
      </p>
      <div className="grid min-w-0 gap-2 sm:grid-cols-3">
        <label className="grid min-w-0 gap-1 text-xs font-medium text-slate-700">
          Handle
          <TextInput data-testid={`conn-account-${channel}-handle`} value={handle} placeholder="@yourbrand" onChange={(event) => setHandle(event.target.value)} />
        </label>
        <label className="grid min-w-0 gap-1 text-xs font-medium text-slate-700">
          Page link
          <TextInput data-testid={`conn-account-${channel}-page`} value={pageUrl} placeholder="https://…" inputMode="url" onChange={(event) => setPageUrl(event.target.value)} />
        </label>
        <label className="grid min-w-0 gap-1 text-xs font-medium text-slate-700">
          How it gets posted
          <Select data-testid={`conn-account-${channel}-mode`} value={mode} onChange={(event) => setMode(event.target.value as PostingMode)}>
            {MODES.map((item) => (
              <option key={item.value} value={item.value} disabled={item.value === "publisher" && !publisherHere}>
                {item.label}
                {item.value === "publisher" ? publisherNote : ""}
              </option>
            ))}
          </Select>
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" data-testid={`conn-account-${channel}-save`} disabled={!changed} loading={save.isPending} onClick={() => save.mutate({ handle, page_url: pageUrl, mode })}>
          Save
        </Button>
        {error ? (
          <p role="alert" className="text-sm text-rose-700">
            {error.message}
            {error.hint ? ` ${error.hint}` : ""}
          </p>
        ) : null}
      </div>
    </li>
  );
}

function ChannelAccounts({ publisherOn }: { publisherOn: boolean }) {
  const { current } = useBrands();
  const brandId = current?.id ?? "";
  const query = useQuery({
    queryKey: keys.channelAccounts(brandId),
    queryFn: () => api.get<ChannelAccount[]>(`/brands/${encodeURIComponent(brandId)}/channel-accounts`),
    enabled: brandId !== "",
  });
  return (
    <details data-testid="conn-channel-accounts" className="min-w-0 rounded-lg border border-slate-200 bg-white">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-slate-900">Channel accounts{current ? ` for ${current.name}` : ""}</summary>
      {!current ? (
        <p className="px-4 pb-4 text-sm text-slate-600">Set up a brand first.</p>
      ) : query.isPending ? (
        <div className="px-4 pb-4">
          <Loading />
        </div>
      ) : query.error ? (
        <div className="px-4 pb-4">
          <ErrorNote error={query.error} onRetry={() => void query.refetch()} />
        </div>
      ) : (
        <ul className="divide-y divide-slate-100 border-t border-slate-100">
          {(query.data ?? []).map((account) => (
            <AccountRow key={`${brandId}-${account.channel}-${account.handle}-${account.page_url}-${account.mode}`} brandId={brandId} account={account} publisherOn={publisherOn} />
          ))}
        </ul>
      )}
    </details>
  );
}

export default function ConnectionsPage() {
  const { session, can } = useSession();
  const making = useMaking();
  // Posting and showing posts needs Zernio, bringing them in needs Figma; the rest serves posts made here (A239).
  if (!making) {
    return (
      <div data-testid="connections-page" className="mx-auto grid max-w-3xl min-w-0 gap-5">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Connections</h1>
          <p className="mt-1 text-sm text-slate-600">Zernio shows and posts to your LinkedIn page. Figma brings in your finished posts.</p>
        </div>
        <PostingServiceCard />
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white" data-testid="connections-list">
          <li>
            <FigmaCard />
          </li>
        </ul>
      </div>
    );
  }
  return (
    <div data-testid="connections-page" className="mx-auto grid max-w-3xl min-w-0 gap-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Connections</h1>
        <p className="mt-1 text-sm text-slate-600">
          What content0 may read and post to. An admin connects each once for your organisation; content0 never asks for
          your passwords.
        </p>
      </div>
      <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white" data-testid="connections-list">
        <li>
          <FigmaCard />
        </li>
        {ROWS.map((row) => (
          <ConnectionRow key={row.key} row={row} state={session?.connections[row.key]} />
        ))}
      </ul>
      <p data-testid="connections-always" className="text-sm text-slate-700">
        Uploading files and pasting text always work, with or without a connection.
      </p>
      <section className="grid min-w-0 gap-3" data-testid="connections-publishing">
        <h2 className="text-base font-semibold text-slate-900">Publishing</h2>
        {session?.connections.publisher?.state !== "connected" ? (
          <p data-testid="publisher-line" className="text-sm text-slate-700">
            Publisher: none connected. Post from the ready-to-post pack on any approved post.
          </p>
        ) : null}
        <PostingServiceCard />
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
          {PUBLISHING_ROWS.map((row) => (
            <PublishingRowView key={row.key} row={row} state={session?.connections[row.key]} />
          ))}
        </ul>
        {can("admin") ? <ChannelAccounts publisherOn={session?.connections.publisher?.state === "connected"} /> : null}
      </section>
    </div>
  );
}
