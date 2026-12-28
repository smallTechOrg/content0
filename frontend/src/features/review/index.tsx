// The review page (/review; spec/ui.md › Later phases › Review; slice P2-G): the queue of posts in review with
// filters and bulk approve, and the caller's notifications. Opening a post shows its comment threads,
// "Request changes" and "Approve" on the post page.
import { useSession } from "../../app/session";
import { NotificationsPanel } from "./NotificationsPanel";
import { ReviewQueue } from "./ReviewQueue";

export default function ReviewPage() {
  const { can } = useSession();
  return (
    <div className="mx-auto grid w-full min-w-0 max-w-6xl gap-5" data-testid="review-page">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold text-slate-900">Review</h1>
        <p className="text-sm text-slate-600">
          {can("admin")
            ? "Posts waiting for your decision, the oldest first. Open one to comment, request changes or approve it."
            : "Posts waiting for review, the oldest first. Open one to read it and comment."}
        </p>
      </div>
      <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <ReviewQueue />
        <NotificationsPanel />
      </div>
    </div>
  );
}
