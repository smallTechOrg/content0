// Connections (/connections; P3-C): what Zer0 lends content0 for this person and tenant. Google and Figma are
// connected once in Zer0 by a tenant admin; content0 only borrows short-lived access through it. Upload and paste
// never need a connection.
import { useSession } from "../../app/session";
import type { ConnState } from "../../api/types";
import { Badge } from "../../ui";

type Row = { key: "google" | "figma"; name: string; usedFor: string };

const ROWS: Row[] = [
  {
    key: "google",
    name: "Google Drive and Docs",
    usedFor: "Used to import a brand from a Google Doc or Drive folder, and to refresh it when the document changes.",
  },
  {
    key: "figma",
    name: "Figma",
    usedFor: "Used to import a brand's colours, fonts, logos and layout from a Figma file, and to refresh them later.",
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

export default function ConnectionsPage() {
  const { session } = useSession();
  return (
    <div data-testid="connections-page" className="mx-auto grid max-w-3xl min-w-0 gap-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Connections</h1>
        <p className="mt-1 text-sm text-slate-600">
          Google and Figma are connected once in Zer0 by an admin of your organisation. content0 borrows short-lived
          access through Zer0 when it imports or refreshes a brand; it never keeps passwords.
        </p>
      </div>
      <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white" data-testid="connections-list">
        {ROWS.map((row) => (
          <ConnectionRow key={row.key} row={row} state={session?.connections[row.key]} />
        ))}
      </ul>
      <p data-testid="connections-always" className="text-sm text-slate-700">
        Uploading files and pasting text always work, with or without a connection.
      </p>
      <p data-testid="publisher-line" className="text-sm text-slate-700">
        Publisher: none connected. Post from the ready-to-post pack on any approved post.
      </p>
    </div>
  );
}
