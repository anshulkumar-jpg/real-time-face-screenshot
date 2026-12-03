import type { Snapshot } from "../types";

/** Show a snapshot time in the server-configured display timezone (the database stores UTC). */
export function formatLocal(s: Pick<Snapshot, "event_time" | "timezone">): string {
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "medium",
      timeZone: s.timezone,
    }).format(new Date(s.event_time));
  } catch {
    return new Date(s.event_time).toLocaleString();
  }
}

export const deg = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}°`;

/** <input type="datetime-local"> value (browser-local wall time) -> UTC ISO string for the API. */
export function localInputToIso(v: string): string | undefined {
  if (!v) return undefined;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? undefined : d.toISOString();
}
