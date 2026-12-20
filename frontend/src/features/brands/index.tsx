// Entry of the "brands" feature. The router imports this default export; slice P1-G replaces the placeholder
// with the real screen and keeps everything else of the feature inside this directory.
import { FeaturePlaceholder } from "../../ui";

export default function BrandPage() {
  return <FeaturePlaceholder feature="brands" title="Brand" text="The brand page: profile, design system, sources, fonts and logos, versions." />;
}
