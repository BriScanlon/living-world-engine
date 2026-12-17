import { useEffect, useState } from "react";
import { api, Calendar, CalendarDate, WROTE_EVENT } from "./api";

/** The open world's calendar, shared by every view: dates for engine days. Same arithmetic as the backend's
 * graph/calendar.py (keep them together). Loaded once, again after any write (WROTE_EVENT: the calendar dialog, or a
 * world switch, which also reloads it through ``reloadCalendar``). */
let current: Calendar | null = null;
const listeners = new Set<() => void>();

export function reloadCalendar() {
  api.calendar().then((s) => { current = s.calendar; listeners.forEach((f) => f()); }).catch(() => undefined);
}

let started = false;
function start() {
  if (started) return;
  started = true;
  reloadCalendar();
  window.addEventListener(WROTE_EVENT, reloadCalendar);
}

/** The calendar (null: plain day numbers); the component redraws when it changes. */
export function useCalendar(): Calendar | null {
  const [, bump] = useState(0);
  useEffect(() => {
    start();
    const f = () => bump((n) => n + 1);
    listeners.add(f);
    return () => { listeners.delete(f); };
  }, []);
  return current;
}

type Part = { kind: "month"; length: number; month: number } | { kind: "festival"; length: number; name: string };

export function parts(cal: Calendar): Part[] {
  const out: Part[] = cal.festivals.filter((f) => f.after === -1).map((f) => ({ kind: "festival", length: f.days, name: f.name }));
  cal.months.forEach((m, i) => {
    out.push({ kind: "month", length: m.days, month: i });
    cal.festivals.filter((f) => f.after === i).forEach((f) => out.push({ kind: "festival", length: f.days, name: f.name }));
  });
  return out;
}

export const yearLength = (cal: Calendar) => parts(cal).reduce((n, p) => n + p.length, 0);

/** Engine ``day`` as a date ("19 Weeping Fog, 1493 AR"). */
export function dateOf(cal: Calendar, day: number): CalendarDate {
  const n = yearLength(cal);
  const years = Math.floor((day - cal.year_start_day) / n);
  let into = day - cal.year_start_day - years * n;
  const year = cal.year !== null && cal.year !== undefined ? cal.year + years : null;
  let out: CalendarDate = { day, year, month: null, festival: null, date: 1, text: `day ${day}` };
  for (const p of parts(cal)) {
    if (into < p.length) {
      out = p.kind === "month"
        ? { ...out, month: p.month, date: into + 1, text: `${into + 1} ${cal.months[p.month].name}` }
        : { ...out, festival: p.name, date: into + 1, text: p.length === 1 ? p.name : `${p.name}, day ${into + 1}` };
      break;
    }
    into -= p.length;
  }
  if (year !== null) out.text += `, ${year}${cal.era ? ` ${cal.era}` : ""}`;
  return out;
}

/** A day as the world names it: its date (no year when ``short``), else "day N". */
export function dayText(cal: Calendar | null, day: number | null | undefined, short = false): string {
  if (day === null || day === undefined) return "now";
  if (!cal) return `day ${day}`;
  const d = dateOf(cal, day);
  return short && d.year !== null ? d.text.replace(/, [^,]*$/, "") : d.text;
}

/** "19 Weeping Fog" with "day 7" on hover; "day 7" when the world has no calendar. */
export function useDayText() {
  const cal = useCalendar();
  return (day: number | null | undefined, short = false) => dayText(cal, day, short);
}

/** The calendar as loaded (for code outside components, e.g. map popups). */
export const calendarNow = () => current;

/** A day as a date, with "day N" on hover; plain "day N" without a calendar. */
export function Day({ day, short = false, capital = false }: { day: number | null | undefined; short?: boolean; capital?: boolean }) {
  const cal = useCalendar();
  const text = dayText(cal, day, short);
  return <span title={cal && day !== null && day !== undefined ? `day ${day}` : undefined}>{capital ? cap(text) : text}</span>;
}

/** "day 7" -> "Day 7" at the start of a line. */
export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
