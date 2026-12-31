// Whole days by the Lagos calendar (UTC+1, no daylight saving), as YYYY-MM-DD. The API counts the same way.
export const MAX_DAYS = 92; // the API reads at most this many in one request

const iso = (d: Date) => d.toISOString().slice(0, 10);
const utc = (day: string) => new Date(`${day}T00:00:00Z`);
export const todayInLagos = (now: Date = new Date()): string => iso(new Date(now.getTime() + 3_600_000));
export const addDays = (day: string, n: number): string => iso(new Date(utc(day).getTime() + n * 86_400_000));
export const daysBetween = (first: string, last: string): number => Math.round((utc(last).getTime() - utc(first).getTime()) / 86_400_000) + 1;

export type PresetKey = "today" | "week" | "month" | "last-month";
export interface Range { firstDay: string; lastDay: string }

export const PRESETS: readonly { key: PresetKey; label: string; range: (today: string) => Range }[] = [
  { key: "today", label: "Today", range: (t) => ({ firstDay: t, lastDay: t }) },
  { key: "week", label: "Last 7 days", range: (t) => ({ firstDay: addDays(t, -6), lastDay: t }) },
  { key: "month", label: "This month", range: (t) => ({ firstDay: `${t.slice(0, 8)}01`, lastDay: t }) },
  { key: "last-month", label: "Last month", range: (t) => {
    const end = addDays(`${t.slice(0, 8)}01`, -1); // the day before this month began
    return { firstDay: `${end.slice(0, 8)}01`, lastDay: end };
  } },
];
export const DEFAULT_PRESET: PresetKey = "week";

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const real = (day: string) => DAY.test(day) && !Number.isNaN(utc(day).getTime()) && iso(utc(day)) === day;

// Why a range cannot be asked for, or null when it can.
export function rangeProblem({ firstDay, lastDay }: Range): string | null {
  if (!real(firstDay) || !real(lastDay)) return "Choose both days.";
  if (firstDay > lastDay) return "The first day is after the last day.";
  if (daysBetween(firstDay, lastDay) > MAX_DAYS) return `Choose ${MAX_DAYS} days or fewer at a time.`;
  return null;
}

// "31 Dec 2026", or "1 to 31 Dec 2026" style words for the header: both days in full keeps it unambiguous.
const words = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
export const dayWords = (day: string): string => (real(day) ? words.format(utc(day)) : day);
export const rangeWords = (r: Range): string => (r.firstDay === r.lastDay ? dayWords(r.firstDay) : `${dayWords(r.firstDay)} to ${dayWords(r.lastDay)}`);
