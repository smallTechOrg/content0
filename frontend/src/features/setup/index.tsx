// Entry of the "setup" feature. The router imports this default export; slice P1-G replaces the placeholder
// with the real screen and keeps everything else of the feature inside this directory.
import { FeaturePlaceholder } from "../../ui";

export default function SetupPage() {
  return <FeaturePlaceholder feature="setup" title="Set up a brand" text="The setup wizard: name, sources, extract, review the profile and the design system, fonts and logos, save." />;
}
