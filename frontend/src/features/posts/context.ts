// What every panel of the post page gets from the page.
import type { PostDetail, RefineBody } from "../../api/types";

export type PostPanelProps = {
  post: PostDetail;
  /** The person has the editor role and no job is running: edits are possible now. */
  editable: boolean;
  /** The person has the editor role (edits may still be paused while the agent works). */
  canEdit: boolean;
  /** A route answered with the changed post. */
  onDetail: (post: PostDetail) => void;
  /** A route answered 202: a job is now running on the post. */
  onJobStarted: () => Promise<void>;
  /** Start a refine job; the page remembers the request so a failed run can be tried again. */
  refine: (body: RefineBody) => Promise<void>;
};
