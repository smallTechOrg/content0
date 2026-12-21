// Calendar and backlog (spec/ui.md › Later phases › Calendar). Placeholder landed by the contracts slice P2-0;
// slice P2-F replaces this file (and adds its own modules under features/calendar/). The real screen's root
// carries data-testid="calendar-page". The placeholder calls no API.
import { StubPage } from "../../ui";

export default function CalendarPage() {
  return <StubPage title="Calendar" phase={2} text="Themes, cadence, slots and the weekly batch." />;
}
