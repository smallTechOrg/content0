// Small pieces shared by the calendar screen's panels.
import { useQueryClient } from "@tanstack/react-query";
import { useId } from "react";

import { describeError } from "../../api/client";
import type { RequestFormat } from "../../api/types";
import { useToast } from "../../ui";
import { TextInput } from "../../ui";
import { calendarKeys } from "./api";

export const REQUEST_FORMATS: RequestFormat[] = ["auto", "image", "carousel", "video"];

/** A free-text pillar field that suggests the brand's pillars. */
export function PillarInput({ value, onChange, pillars, testId, id, disabled }: { value: string; onChange: (value: string) => void; pillars: string[]; testId: string; id?: string; disabled?: boolean }) {
  const listId = useId();
  return (
    <>
      <TextInput id={id} data-testid={testId} list={listId} value={value} maxLength={120} disabled={disabled} placeholder="Any pillar" onChange={(event) => onChange(event.target.value)} />
      <datalist id={listId}>
        {pillars.map((pillar) => (
          <option key={pillar} value={pillar} />
        ))}
      </datalist>
    </>
  );
}

/** Refresh everything the calendar shows (a change to cadence, a theme or an idea can touch slots too). */
export function useRefreshCalendar() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: calendarKeys.all });
}

/** A toast with the API's message (and hint) for a failed action. */
export function useErrorToast() {
  const toast = useToast();
  return (error: unknown) => {
    const { message, hint } = describeError(error);
    toast.show(hint ? `${message} ${hint}` : message, "error");
  };
}

export function ReadOnlyNote({ text, testId }: { text: string; testId?: string }) {
  return (
    <p data-testid={testId} className="rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600">
      {text}
    </p>
  );
}
