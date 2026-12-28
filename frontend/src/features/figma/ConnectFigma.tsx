// Connecting Figma (A232): an admin pastes a personal access token once; it is stored encrypted and never shown
// again. A deployment run with Zer0 can lend the organisation's Figma instead, then nothing is pasted.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";

import { api, describeError } from "../../api/client";
import type { FigmaConnection, FigmaTokenUpdate } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Badge, Button, ErrorNote, TextInput, useToast } from "../../ui";
import { Loading } from "../posts/shared";
import { figmaKeys, useFigmaConnection } from "./api";

const TOKEN_HELP = "https://help.figma.com/hc/en-us/articles/8085703771159-Manage-personal-access-tokens";

function useSaved(done?: () => void) {
  const client = useQueryClient();
  return (state: FigmaConnection) => {
    client.setQueryData(figmaKeys.connection, state);
    void client.invalidateQueries({ queryKey: figmaKeys.all });
    void client.invalidateQueries({ queryKey: keys.session });
    done?.();
  };
}

/** The steps and the one field. Shown to admins; others are told whom to ask. */
export function FigmaTokenForm({ onSaved }: { onSaved?: () => void }) {
  const { can } = useSession();
  const toast = useToast();
  const [token, setToken] = useState("");
  const saved = useSaved(onSaved);
  const save = useMutation({
    mutationFn: (value: string) => api.put<FigmaConnection>("/figma/connection", { token: value } satisfies FigmaTokenUpdate),
    onSuccess: (state) => {
      setToken("");
      saved(state);
      toast.show("Figma connected", "success");
    },
  });
  const value = token.trim();
  if (!can("admin")) {
    return (
      <p className="text-sm text-slate-700" data-testid="figma-ask-admin">
        Ask an admin of your workspace to connect Figma here. Uploading files works without it.
      </p>
    );
  }
  const error = save.error ? describeError(save.error) : null;
  return (
    <form
      data-testid="figma-token-form"
      className="grid min-w-0 gap-3"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        if (value) save.mutate(value);
      }}
    >
      <ol className="grid list-decimal gap-1 pl-5 text-sm text-slate-700">
        <li>In Figma, open the file browser, click your name at the top left, then Settings › Security.</li>
        <li>Under Personal access tokens choose “Generate new token”. Tick “File content: read”, nothing else is needed.</li>
        <li>Copy the token and paste it here. Use an account that can open the file with your posts.</li>
      </ol>
      <label className="grid min-w-0 gap-1 text-sm font-medium text-slate-800">
        Figma token
        <TextInput
          type="password"
          autoComplete="off"
          spellCheck={false}
          data-testid="figma-token"
          placeholder="figd_…"
          value={token}
          disabled={save.isPending}
          onChange={(event) => setToken(event.target.value)}
        />
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" data-testid="figma-connect" disabled={!value} loading={save.isPending}>
          Connect Figma
        </Button>
        <a href={TOKEN_HELP} target="_blank" rel="noopener noreferrer" className="text-sm font-medium text-indigo-700 hover:underline">
          Figma's own guide
        </a>
      </div>
      {error ? (
        <p role="alert" data-testid="figma-token-error" className="break-words text-sm text-rose-700">
          {error.message}
          {error.hint ? ` ${error.hint}` : ""}
        </p>
      ) : null}
    </form>
  );
}

/** The Figma row on Connections: what is in use, replace or remove the pasted token. */
export function FigmaCard() {
  const { session, can } = useSession();
  const actionUrl = session?.connections.figma?.action_url;
  const toast = useToast();
  const query = useFigmaConnection();
  const [replacing, setReplacing] = useState(false);
  const saved = useSaved(() => setReplacing(false));
  const remove = useMutation({
    mutationFn: () => api.delete<FigmaConnection>("/figma/connection"),
    onSuccess: (state) => {
      saved(state);
      toast.show("Figma token removed", "success");
    },
  });
  if (query.isPending) return <Loading label="Loading Figma…" />;
  if (query.error || !query.data) return <ErrorNote error={query.error} onRetry={() => void query.refetch()} />;
  const state = query.data;
  const connected = state.state === "connected";
  return (
    <div data-testid="connection-figma" data-state={state.state} data-source={state.source} className="grid min-w-0 gap-3 px-4 py-4">
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-slate-900">Figma</p>
          <p className="text-sm text-slate-600">Brings your finished posts in to schedule, and a brand's colours, fonts and logos.</p>
          {state.reason ? (
            <p data-testid="connection-figma-reason" className="mt-1 break-words text-sm text-slate-700">
              {state.reason}
              {connected && state.token_hint ? ` The token ends in ${state.token_hint}.` : ""}
            </p>
          ) : null}
          {!connected && actionUrl ? (
            <a href={actionUrl} target="_blank" rel="noopener noreferrer" data-testid="connection-figma-action" className="mt-1 inline-block text-sm font-medium text-indigo-700 hover:underline">
              Or connect it in Zer0
            </a>
          ) : null}
        </div>
        <Badge tone={connected ? "success" : state.state === "unavailable" ? "warning" : "neutral"}>
          {connected ? "Connected" : state.state === "unavailable" ? "Unavailable" : "Not connected"}
        </Badge>
      </div>
      {!connected || replacing ? <FigmaTokenForm onSaved={() => setReplacing(false)} /> : null}
      {connected && can("admin") ? (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" data-testid="figma-replace" onClick={() => setReplacing((value) => !value)}>
            {replacing ? "Keep the token" : state.source === "tenant" ? "Replace the token" : "Use your own token"}
          </Button>
          {state.source === "tenant" ? (
            <Button size="sm" variant="ghost" data-testid="figma-remove" loading={remove.isPending} onClick={() => remove.mutate()}>
              Remove
            </Button>
          ) : null}
        </div>
      ) : null}
      {remove.error ? <ErrorNote error={remove.error} /> : null}
    </div>
  );
}
