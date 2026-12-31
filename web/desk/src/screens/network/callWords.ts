import { formatCount, formatDayWAT, formatTimeWAT } from "../../lib/format";
import type { CallPeriod, CallsSummary, CallType } from "./types";

// The words and periods the Calls and Live calls tabs share.
export const EVERY = 15_000; // how often both refresh, in milliseconds
export const MAY_BE_OVER_AFTER = 2 * 3600; // seconds: past this a live call is marked, its hang-up may never have been recorded
export const PERIODS: readonly { key: CallPeriod; label: string; words: string }[] = [
  { key: "hour", label: "Last hour", words: "the last hour" },
  { key: "day", label: "Last 24 hours", words: "the last 24 hours" },
  { key: "week", label: "Last 7 days", words: "the last 7 days" },
];
export const TYPE_LABEL: Record<CallType, string> = { on_net: "Ratelplus to Ratelplus", outgoing: "To another network", incoming: "From another network", other: "Short code or unknown" };
export const TYPES = Object.keys(TYPE_LABEL) as CallType[];

export const calls = (n: number) => `${formatCount(n)} ${n === 1 ? "call" : "calls"}`;

// The name of each bar, and what is written under it: a label under each one would not fit.
export function barNames(s: CallsSummary): { name: string; label: string }[] {
  const every = s.period === "hour" ? 3 : s.period === "day" ? 4 : 1;
  return s.bars.map((b, i) => {
    const name = s.period === "week" ? formatDayWAT(b.start) : formatTimeWAT(b.start);
    return { name, label: i % every === 0 ? name : "" };
  });
}
