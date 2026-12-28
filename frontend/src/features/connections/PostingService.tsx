// The posting service card (A222-A229): paste Zernio's API key once, then for the current brand pick which
// connected account each channel (LinkedIn company page, X, Instagram) posts through. Accounts are connected on
// Zernio's own screen (opened in a new tab); content0 never sees those passwords.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";

import { api, describeError } from "../../api/client";
import type {
  BrandPosting,
  Channel,
  ChannelAccount,
  ChannelConnection,
  ConnectLink,
  ConnectLinkRequest,
  PickAccount,
  PostingKeyUpdate,
  PostingServiceState,
  ServiceAccountView,
  ServiceChannelState,
} from "../../api/types";
import { keys } from "../../app/query";
import { useBrands, useSession } from "../../app/session";
import { Badge, Button, ErrorNote, Select, TextInput, useToast } from "../../ui";
import type { BadgeTone } from "../../ui";
import { Loading } from "../posts/shared";
import {
  CHANNEL_STATE_LABELS,
  CONNECT_LABELS,
  postingKeys,
  SERVICE_CHANNEL_NAMES,
  SERVICE_CHANNELS,
  useBrandPosting,
  usePostingState,
} from "../publish/posting";

const enc = encodeURIComponent;

const STATE_TONES: Record<ServiceChannelState, BadgeTone> = {
  not_connected: "neutral",
  connected: "success",
  needs_reconnect: "warning",
  error: "danger",
};

const SOURCE_TEXT: Record<PostingServiceState["source"], string> = {
  tenant: "Key saved for your whole organisation.",
  brand: "This brand uses its own key.",
  deployment: "Key set for this whole deployment by the operator.",
  none: "",
};

function InlineError({ error, testId }: { error: unknown; testId: string }) {
  if (!error) return null;
  const { message, hint } = describeError(error);
  return (
    <p role="alert" data-testid={testId} className="break-words text-sm text-rose-700">
      {message}
      {hint ? ` ${hint}` : ""}
    </p>
  );
}

/** Everything a key or account change can touch. */
function useRefreshPosting() {
  const client = useQueryClient();
  return (brandId: string) => {
    void client.invalidateQueries({ queryKey: postingKeys.all });
    void client.invalidateQueries({ queryKey: keys.session });
    void client.invalidateQueries({ queryKey: keys.channelAccounts(brandId) });
    void client.invalidateQueries({ queryKey: ["post"] }); // publishing states of open posts
  };
}

function KeyForm({ brandId }: { brandId: string }) {
  const toast = useToast();
  const client = useQueryClient();
  const refresh = useRefreshPosting();
  const [key, setKey] = useState("");
  const save = useMutation({
    mutationFn: (apiKey: string) => api.put<PostingServiceState>("/posting-service", { service: "zernio", api_key: apiKey } satisfies PostingKeyUpdate),
    onSuccess: (state) => {
      setKey("");
      client.setQueryData(postingKeys.state(brandId), state);
      toast.show("Zernio connected", "success");
      refresh(brandId);
    },
  });
  const value = key.trim();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value) save.mutate(value);
  };
  return (
    <form onSubmit={submit} className="grid min-w-0 gap-2" data-testid="conn-posting-form">
      <label className="grid min-w-0 gap-1 text-sm font-medium text-slate-800">
        Zernio API key
        <TextInput
          type="password"
          autoComplete="off"
          spellCheck={false}
          data-testid="conn-posting-key"
          placeholder="Paste the key from Zernio › Settings › API keys"
          value={key}
          onChange={(event) => setKey(event.target.value)}
        />
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" data-testid="conn-posting-connect" disabled={!value} loading={save.isPending}>
          Connect Zernio
        </Button>
      </div>
      <InlineError error={save.error} testId="conn-posting-error" />
    </form>
  );
}

function accountLabel(account: ServiceAccountView): string {
  const handle = account.handle && account.handle !== account.name ? ` (${account.handle})` : "";
  const note = account.note ? ` — ${account.note}` : account.state === "needs_reconnect" ? " — needs reconnecting" : "";
  return `${account.name || account.handle || account.id}${handle}${note}`;
}

function ChannelPick({ brandId, connection, accounts }: { brandId: string; connection: ChannelConnection; accounts: ServiceAccountView[] }) {
  const toast = useToast();
  const client = useQueryClient();
  const refresh = useRefreshPosting();
  const channel: Channel = connection.channel;
  const mine = accounts.filter((account) => account.channel === channel);
  const firstPickable = mine.find((account) => account.pickable)?.id ?? "";
  const [chosen, setChosen] = useState<string>(connection.account_id ?? firstPickable);
  const selected = mine.some((account) => account.id === chosen && account.pickable) ? chosen : "";

  const pick = useMutation({
    mutationFn: (accountId: string | null) =>
      api.put<ChannelAccount[]>(`/brands/${enc(brandId)}/channel-accounts/${channel}/service-account`, { account_id: accountId } satisfies PickAccount),
    onSuccess: (rows, accountId) => {
      client.setQueryData(keys.channelAccounts(brandId), rows);
      toast.show(accountId ? `${SERVICE_CHANNEL_NAMES[channel]} posts through Zernio` : `${SERVICE_CHANNEL_NAMES[channel]} is posted by hand again`, "success");
      refresh(brandId);
    },
  });
  const reconnect = connection.state === "needs_reconnect";
  const link = useMutation({
    mutationFn: () => api.post<ConnectLink>("/posting-service/connect-link", { brand_id: brandId, channel, reconnect } satisfies ConnectLinkRequest),
    onSuccess: (result) => {
      window.open(result.url, "_blank", "noopener,noreferrer");
      toast.show("Finish in the Zernio tab, then choose Refresh accounts", "info");
    },
  });
  const current = connection.account_id;

  return (
    <li data-testid={`conn-posting-channel-${channel}`} data-state={connection.state} className="grid min-w-0 gap-2 px-4 py-4">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 break-words text-sm font-medium text-slate-900">
          {SERVICE_CHANNEL_NAMES[channel]}
          {current && connection.account_name ? <span className="font-normal text-slate-600"> · {connection.account_name}</span> : null}
        </p>
        <Badge tone={STATE_TONES[connection.state]} data-testid={`conn-posting-state-${channel}`} data-state={connection.state}>
          {CHANNEL_STATE_LABELS[connection.state]}
        </Badge>
      </div>
      {connection.reason ? (
        <p data-testid={`conn-posting-reason-${channel}`} className="break-words text-sm text-slate-700">
          {connection.reason}
        </p>
      ) : null}
      {mine.length > 0 ? (
        <label className="grid min-w-0 gap-1 text-xs font-medium text-slate-700">
          Account in Zernio
          <Select data-testid={`conn-posting-account-${channel}`} value={selected} onChange={(event) => setChosen(event.target.value)}>
            {selected === "" ? <option value="">Choose an account</option> : null}
            {mine.map((account) => (
              <option key={account.id} value={account.id} disabled={!account.pickable}>
                {accountLabel(account)}
              </option>
            ))}
          </Select>
        </label>
      ) : (
        <p className="text-sm text-slate-600" data-testid={`conn-posting-none-${channel}`}>
          No {channel === "linkedin" ? "LinkedIn page" : SERVICE_CHANNEL_NAMES[channel]} account is connected in Zernio yet.
        </p>
      )}
      {mine
        .filter((account) => account.note)
        .map((account) => (
          <p key={account.id} className="break-words text-xs text-slate-500" data-testid={`conn-posting-note-${channel}`}>
            {account.name}: {account.note}
          </p>
        ))}
      <div className="flex flex-wrap items-center gap-2">
        {mine.length > 0 ? (
          <Button size="sm" data-testid={`conn-posting-use-${channel}`} disabled={!selected || selected === current} loading={pick.isPending && pick.variables !== null} onClick={() => pick.mutate(selected)}>
            Use this account
          </Button>
        ) : null}
        {current ? (
          <Button size="sm" variant="ghost" data-testid={`conn-posting-stop-${channel}`} loading={pick.isPending && pick.variables === null} onClick={() => pick.mutate(null)}>
            Stop posting here
          </Button>
        ) : null}
        <Button size="sm" variant="secondary" data-testid={`conn-posting-connect-${channel}`} loading={link.isPending} onClick={() => link.mutate()}>
          {reconnect ? "Reconnect" : CONNECT_LABELS[channel]}
        </Button>
      </div>
      <InlineError error={pick.error ?? link.error} testId={`conn-posting-error-${channel}`} />
    </li>
  );
}

function BrandChannels({ brandId, brandName }: { brandId: string; brandName: string }) {
  const query = useBrandPosting(brandId, true);
  const data: BrandPosting | undefined = query.data;
  return (
    <div className="grid min-w-0 gap-2" data-testid="conn-posting-brand">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 break-words text-sm font-medium text-slate-900">Where {brandName} posts</p>
        <Button size="sm" variant="secondary" data-testid="conn-posting-refresh" loading={query.isFetching} onClick={() => void query.refetch()}>
          Refresh accounts
        </Button>
      </div>
      {query.isPending ? (
        <Loading label="Loading the accounts in Zernio…" />
      ) : query.error || !data ? (
        <ErrorNote error={query.error} onRetry={() => void query.refetch()} testId="conn-posting-brand-error" />
      ) : (
        <>
          {data.accounts_error ? (
            <p role="alert" className="break-words rounded-md border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900" data-testid="conn-posting-accounts-error">
              Zernio could not be read: {data.accounts_error} The picks below stay as they are.
            </p>
          ) : null}
          <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">
            {SERVICE_CHANNELS.map((channel) => {
              const connection: ChannelConnection = data.channels.find((item) => item.channel === channel) ?? {
                channel,
                state: "not_connected",
                account_id: null,
                account_name: "",
                account_kind: null,
                reason: null,
              };
              return (
                <ChannelPick
                  key={`${brandId}-${channel}-${connection.account_id ?? ""}-${data.accounts.length}`}
                  brandId={brandId}
                  connection={connection}
                  accounts={data.accounts}
                />
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
}

export function PostingServiceCard() {
  const { can } = useSession();
  const { current } = useBrands();
  const brandId = current?.id ?? "";
  const admin = can("admin");
  const toast = useToast();
  const client = useQueryClient();
  const refresh = useRefreshPosting();
  const query = usePostingState(brandId);
  const state = query.data;
  const remove = useMutation({
    mutationFn: () => api.delete<PostingServiceState>(state?.source === "brand" ? `/posting-service?brand_id=${enc(brandId)}` : "/posting-service"),
    onSuccess: (next) => {
      client.setQueryData(postingKeys.state(brandId), next);
      toast.show("Zernio key removed", "success");
      refresh(brandId);
    },
  });
  const connected = state?.state === "connected" || state?.state === "error";

  return (
    <div data-testid="conn-posting" data-state={state?.state ?? "loading"} className="grid min-w-0 gap-3 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-slate-900">Posting service</p>
          <p className="text-sm text-slate-600">
            Zernio posts approved posts to your LinkedIn company page, X and Instagram at their time, even if content0 is down, and brings their numbers back.
          </p>
        </div>
        {state ? (
          <Badge tone={state.state === "connected" ? "success" : state.state === "error" ? "danger" : "neutral"}>
            {state.state === "connected" ? "Connected" : state.state === "error" ? "Error" : "Not connected"}
          </Badge>
        ) : null}
      </div>
      {query.isPending ? (
        <Loading label="Loading the posting service…" />
      ) : query.error || !state ? (
        <ErrorNote error={query.error} onRetry={() => void query.refetch()} testId="conn-posting-load-error" />
      ) : connected ? (
        <>
          <div className="grid min-w-0 gap-1">
            <p data-testid="conn-posting-status" className="break-words text-sm text-slate-800">
              {state.label} connected{state.key_hint ? ` · key …${state.key_hint}` : ""}
            </p>
            {SOURCE_TEXT[state.source] ? (
              <p data-testid="conn-posting-source" className="text-xs text-slate-600">
                {SOURCE_TEXT[state.source]}
              </p>
            ) : null}
            {state.state === "error" ? (
              <p role="alert" className="break-words text-sm text-rose-700" data-testid="conn-posting-reason">
                {state.reason}
              </p>
            ) : null}
            {!state.webhook_registered && state.webhook_url ? (
              <p data-testid="conn-posting-webhook" className="min-w-0 break-all text-xs text-slate-500">
                Webhook address to add in Zernio (optional): {state.webhook_url}
              </p>
            ) : null}
          </div>
          {admin && state.source !== "deployment" ? (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="ghost" data-testid="conn-posting-remove" loading={remove.isPending} onClick={() => remove.mutate()}>
                Remove key
              </Button>
              <InlineError error={remove.error} testId="conn-posting-remove-error" />
            </div>
          ) : null}
          {admin && current ? <BrandChannels brandId={brandId} brandName={current.name} /> : null}
          {admin && !current ? <p className="text-sm text-slate-600">Set up a brand first, then pick its accounts here.</p> : null}
        </>
      ) : admin ? (
        <KeyForm brandId={brandId} />
      ) : (
        <p className="text-sm text-slate-700" data-testid="conn-posting-ask-admin">
          An admin of your organisation pastes the Zernio API key here. Until then, post from the ready-to-post pack.
        </p>
      )}
    </div>
  );
}
