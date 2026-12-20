// Labelled stub pages for the screens of later phases (spec/ui.md › Shell).
import { useSession } from "../../app/session";
import type { ConnState } from "../../api/types";
import { Badge, StubPage } from "../../ui";

export function CalendarStub() {
  return <StubPage title="Calendar" phase={2} text="Themes, cadence, slots and the weekly batch." />;
}

export function ReviewStub() {
  return <StubPage title="Review" phase={2} text="The review queue for the content head." />;
}

export function PropertiesStub() {
  return (
    <StubPage title="Properties" phase={2} text="Your website, blog and social accounts: what was said, what to repurpose." />
  );
}

export function PerformanceStub() {
  return <StubPage title="Performance" phase={4} text="Results per post and channel." />;
}

function ConnectionRow({ testId, name, state }: { testId: string; name: string; state: ConnState | undefined }) {
  const connected = state?.state === "connected";
  return (
    <li data-testid={testId} className="flex flex-wrap items-start justify-between gap-2 px-3 py-3">
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-900">{name}</p>
        <p className="text-sm text-slate-600">{state?.reason ?? "Connections come through Zer0 (phase 3)"}</p>
      </div>
      <Badge tone={connected ? "success" : "neutral"}>{connected ? "Connected" : "Not connected"}</Badge>
    </li>
  );
}

export function ConnectionsStub() {
  const { session } = useSession();
  return (
    <StubPage title="Connections" phase={3} text="Connections come through Zer0 in phase 3.">
      <ul className="divide-y divide-slate-100 rounded-md border border-slate-200" data-testid="connections-list">
        <ConnectionRow testId="connection-google" name="Google Drive" state={session?.connections.google} />
        <ConnectionRow testId="connection-figma" name="Figma" state={session?.connections.figma} />
      </ul>
      <p data-testid="publisher-line" className="mt-4 text-sm text-slate-700">
        Publisher: none connected. Post from the ready-to-post pack on any approved post.
      </p>
    </StubPage>
  );
}
