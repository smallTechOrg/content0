// /add: finished posts go in here, from Figma or as files (A235). ?tab=upload opens the files side; ?date (from the
// Calendar) is the day of the first post; ?slot ties an uploaded post to a time slot, so it opens on the files side.
import { Link, useSearchParams } from "react-router";

import { useBrands, useSession } from "../../app/session";
import { EmptyState, ErrorNote, Tabs } from "../../ui";
import type { TabItem } from "../../ui";
import { FigmaTab } from "../figma/FigmaTab";
import { linkButtonClass, Loading } from "../posts/shared";
import { UploadForm } from "../upload";

type TabKey = "figma" | "upload";

const TABS: TabItem<TabKey>[] = [
  { key: "figma", label: "From Figma" },
  { key: "upload", label: "Upload files" },
];

export default function AddPostPage() {
  const [params, setParams] = useSearchParams();
  const { can } = useSession();
  const { brands, current, loading, error, refetch } = useBrands();
  const tab: TabKey = params.get("tab") === "upload" || params.get("slot") ? "upload" : "figma";
  const dateParam = params.get("date") ?? "";
  const date = /^\d{4}-\d{2}-\d{2}$/.test(dateParam) ? dateParam : "";

  if (loading) return <Loading />;
  if (error) return <ErrorNote error={error} onRetry={() => void refetch()} />;
  if (!can("editor")) {
    return <EmptyState testId="add-forbidden" title="You can look, not add" text="Adding a post needs the editor role. Ask an admin of your workspace." />;
  }
  const brand = current && current.version !== null ? current : (brands.find((item) => item.version !== null) ?? null);
  if (!brand) {
    return (
      <EmptyState
        testId="add-no-brand"
        title="Set up a brand first"
        text="A post belongs to a brand. Set one up, then come back."
        action={
          <Link to="/setup" className={linkButtonClass("primary")}>
            Set up a brand
          </Link>
        }
      />
    );
  }

  const choose = (key: TabKey) =>
    setParams(
      (value) => {
        const next = new URLSearchParams(value);
        if (key === "upload") next.set("tab", "upload");
        else next.delete("tab");
        if (key === "figma") next.delete("slot"); // a slot takes files; a Figma post brings its own day
        return next;
      },
      { replace: true },
    );

  return (
    <div className="mx-auto grid w-full min-w-0 max-w-6xl gap-4" data-testid="add-page">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Add posts</h1>
        <p className="mt-1 text-sm text-slate-600">
          Finished posts for <span className="font-medium text-slate-800">{brand.name}</span>: bring them in, give each its caption and day, and schedule them.
        </p>
      </div>
      <Tabs tabs={TABS} active={tab} onChange={choose} testIdPrefix="add-tab" label="Where the posts come from" />
      {tab === "figma" ? <FigmaTab key={brand.id} brand={brand} date={date} /> : <UploadForm embedded />}
    </div>
  );
}
