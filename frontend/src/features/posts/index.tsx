// Entry of the "posts" feature. The router imports this default export; slice P1-H replaces the placeholder
// with the real screen and keeps everything else of the feature inside this directory.
import { FeaturePlaceholder } from "../../ui";

export default function PostPage() {
  return <FeaturePlaceholder feature="posts" title="Post" text="The post page: run progress, plan, captions, the visual with its checks, the ready-to-post pack and history." />;
}
