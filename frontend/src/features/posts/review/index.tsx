// Mount point on the post page for review: comment threads, "Request changes" (spec/ui.md › Later phases ›
// Review). Landed by the contracts slice P2-0 between the visual and the ready-to-post pack; slice P2-G fills
// it in (and may add modules under features/posts/review/). Until then it renders nothing and calls no API.
import type { PostDetail } from "../../../api/types";

export type PostReviewProps = {
  post: PostDetail;
  /** Call after a change that moves the post (request changes): the page reloads the post. */
  onChanged: () => void;
};

export function PostReview(_props: PostReviewProps) {
  return null;
}
