// Calendar settings: the tenant's time zone and the weekly run (admin edits; others read).
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { CalendarSettings, CalendarSettingsUpdate, Weekday } from "../../api/types";
import { useSession } from "../../app/session";
import { Button, ErrorNote, Field, Select, TextInput, useToast } from "../../ui";
import { Section } from "../posts/shared";
import { calendarKeys } from "./api";
import { browserTimeZone, knownTimeZones, TIME_RE, WEEKDAYS, weekdayName } from "./model";
import { ReadOnlyNote, useErrorToast, useRefreshCalendar } from "./parts";

function useSaveSettings() {
  const client = useQueryClient();
  const refresh = useRefreshCalendar();
  return useMutation({
    mutationFn: (body: CalendarSettingsUpdate) => api.put<CalendarSettings>("/calendar/settings", body),
    onSuccess: (saved) => {
      client.setQueryData(calendarKeys.settings, saved);
      void refresh();
    },
  });
}

/** The first-use prompt: no time zone is set yet; an admin can take the browser's with one click. */
export function TimeZonePrompt({ settings }: { settings: CalendarSettings }) {
  const { can } = useSession();
  const toast = useToast();
  const showError = useErrorToast();
  const save = useSaveSettings();
  const zone = browserTimeZone();
  if (settings.timezone) return null;
  return (
    <div data-testid="tz-prompt" className="flex flex-wrap items-center gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      <p className="min-w-0 flex-1">
        No time zone is set for your workspace yet, so the calendar uses {settings.effective_timezone}.
        {can("admin") ? ` Your browser is in ${zone}.` : " An admin can set it."}
      </p>
      {can("admin") ? (
        <Button
          size="sm"
          variant="secondary"
          data-testid="tz-use-browser"
          loading={save.isPending}
          onClick={() =>
            save.mutate(
              { timezone: zone },
              { onSuccess: () => toast.show(`Time zone set to ${zone}`, "success"), onError: showError },
            )
          }
        >
          Use {zone}
        </Button>
      ) : null}
    </div>
  );
}

export function SettingsPanel({ settings }: { settings: CalendarSettings }) {
  const { can } = useSession();
  const admin = can("admin");
  const toast = useToast();
  const save = useSaveSettings();
  const [timezone, setTimezone] = useState(settings.timezone ?? "");
  const [enabled, setEnabled] = useState(settings.weekly_run.enabled);
  const [weekday, setWeekday] = useState<Weekday>(settings.weekly_run.weekday);
  const [time, setTime] = useState(settings.weekly_run.time);
  const zones = knownTimeZones();
  const browser = browserTimeZone();

  useEffect(() => {
    setTimezone(settings.timezone ?? "");
    setEnabled(settings.weekly_run.enabled);
    setWeekday(settings.weekly_run.weekday);
    setTime(settings.weekly_run.time);
  }, [settings]);

  const timeError = TIME_RE.test(time) ? undefined : "Use HH:MM, for example 09:00.";
  const zoneError = timezone.trim() === "" ? "Choose a time zone." : zones.length > 0 && !zones.includes(timezone.trim()) && timezone.trim() !== "UTC" ? "Not a known time zone name." : undefined;

  const submit = () => {
    if (timeError || zoneError) return;
    save.mutate(
      { timezone: timezone.trim(), weekly_run: { enabled, weekday, time } },
      { onSuccess: () => toast.show("Calendar settings saved", "success") },
    );
  };

  return (
    <Section title="Calendar settings" testId="calendar-settings" note="Dates and times of the calendar are in this time zone. Weeks start on Monday.">
      {!admin ? (
        <div className="space-y-2 text-sm text-slate-700" data-testid="settings-readonly">
          <p>
            Time zone: <span className="font-medium">{settings.timezone ?? `${settings.effective_timezone} (not set yet)`}</span>
          </p>
          <p>
            Weekly proposal:{" "}
            <span className="font-medium">
              {settings.weekly_run.enabled ? `${weekdayName(settings.weekly_run.weekday)} at ${settings.weekly_run.time}` : "off (run by hand only)"}
            </span>
          </p>
          <ReadOnlyNote text="Only an admin changes these settings." />
        </div>
      ) : (
        <form
          className="grid min-w-0 gap-4 sm:grid-cols-2"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <div className="sm:col-span-2">
            <Field label="Time zone" hint={zones.length > 0 ? "An IANA name, for example Europe/Berlin." : undefined} error={zoneError}>
              {(id) => (
                <div className="flex min-w-0 flex-wrap gap-2">
                  <TextInput id={id} data-testid="settings-timezone" list="calendar-zones" className="min-w-0 flex-1" value={timezone} onChange={(event) => setTimezone(event.target.value)} />
                  <Button variant="secondary" size="sm" data-testid="settings-use-browser-tz" onClick={() => setTimezone(browser)}>
                    Use the browser's ({browser})
                  </Button>
                </div>
              )}
            </Field>
            <datalist id="calendar-zones">
              {zones.map((zone) => (
                <option key={zone} value={zone} />
              ))}
            </datalist>
          </div>
          <label className="flex items-center gap-2 text-sm text-slate-800 sm:col-span-2">
            <input type="checkbox" data-testid="settings-run-enabled" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} />
            Propose the coming week by itself once a week
          </label>
          <Field label="Weekly proposal day">
            {(id) => (
              <Select id={id} data-testid="settings-run-weekday" value={weekday} disabled={!enabled} onChange={(event) => setWeekday(Number(event.target.value) as Weekday)}>
                {WEEKDAYS.map((day) => (
                  <option key={day.key} value={day.key}>
                    {day.long}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Weekly proposal time" error={timeError}>
            {(id) => <TextInput id={id} type="time" data-testid="settings-run-time" value={time} disabled={!enabled} onChange={(event) => setTime(event.target.value)} />}
          </Field>
          {save.error ? (
            <div className="sm:col-span-2">
              <ErrorNote error={save.error} />
            </div>
          ) : null}
          <div className="sm:col-span-2">
            <Button type="submit" data-testid="settings-save" loading={save.isPending} disabled={Boolean(timeError || zoneError)}>
              Save settings
            </Button>
          </div>
        </form>
      )}
    </Section>
  );
}
