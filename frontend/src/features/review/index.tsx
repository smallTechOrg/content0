// The review queue (spec/ui.md › Later phases › Review). Placeholder landed by the contracts slice P2-0;
// slice P2-G replaces this file. The real screen's root carries data-testid="review-page". The placeholder
// calls no API.
import { StubPage } from "../../ui";

export default function ReviewPage() {
  return <StubPage title="Review" phase={2} text="The review queue for the content head." />;
}
