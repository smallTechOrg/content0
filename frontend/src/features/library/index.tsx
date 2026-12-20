// Entry of the "library" feature. The router imports this default export; slice P1-H replaces the placeholder
// with the real screen and keeps everything else of the feature inside this directory.
import { FeaturePlaceholder } from "../../ui";

export default function LibraryPage() {
  return <FeaturePlaceholder feature="library" title="Library" text="Every post of this tenant, with filters by brand, status, channel and format." />;
}
