// Entry of the "create" feature. The router imports this default export; slice P1-H replaces the placeholder
// with the real screen and keeps everything else of the feature inside this directory.
import { FeaturePlaceholder } from "../../ui";

export default function CreatePage() {
  return <FeaturePlaceholder feature="create" title="Create a post" text="The create form: topic, channels, format, creative direction and references." />;
}
