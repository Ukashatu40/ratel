import { formatCount, formatDayWAT, formatTimeWAT } from "../../lib/format";
import type { CallNetwork, CallPeriod, CallsSummary, CallType, WrongNumber } from "./types";

// The words and periods the Calls and Live calls tabs share.
export const EVERY = 15_000; // how often both refresh, in milliseconds
export const MAY_BE_OVER_AFTER = 2 * 3600; // seconds: past this a live call is marked, its hang-up may never have been recorded
export const PERIODS: readonly { key: CallPeriod; label: string; words: string }[] = [
  { key: "hour", label: "Last hour", words: "the last hour" },
  { key: "day", label: "Last 24 hours", words: "the last 24 hours" },
  { key: "week", label: "Last 7 days", words: "the last 7 days" },
];
export const TYPE_LABEL: Record<CallType, string> = { on_net: "Ratelplus to Ratelplus", outgoing: "To other networks", incoming: "From other networks", other: "Short code or unknown", wrong_number: "Wrong number dialled" };
export const TYPES = Object.keys(TYPE_LABEL) as CallType[];

export const NETWORK_LABEL: Record<CallNetwork, string> = {
  mtn: "MTN", airtel: "Airtel", glo: "Glo", t2: "T2 (9mobile)", ntel: "ntel", smile: "Smile", mafab: "Mafab", landline: "Landline",
  shared: "0700 or 0800 number", other_nigerian: "Other Nigerian network", international: "Outside Nigeria", unknown: "Unknown network",
};
export const NETWORKS = Object.keys(NETWORK_LABEL) as CallNetwork[];
// How the ones that are not a name read after "To" and "From".
const AFTER_TO: Partial<Record<CallNetwork, string>> = {
  landline: "a landline", shared: "a 0700 or 0800 number", other_nigerian: "another Nigerian network", international: "a number outside Nigeria", unknown: "an unknown network",
};
export const NETWORK_NOTE = "A network's name comes from the number's first digits, as the NCC gave them out. A number whose owner moved to another network still shows the first one.";

// What was wrong with it, in words customer care can pass on.
export const WRONG_NUMBER: Record<WrongNumber, string> = { no_zero: "No 0 in front", too_few_digits: "Too few digits", too_many_digits: "Too many digits" };

// "To MTN", "From a landline". A call that joined no other network has only its type.
export function callTypeWords(type: CallType, network: CallNetwork | null): string {
  if (network === null || (type !== "outgoing" && type !== "incoming")) return TYPE_LABEL[type];
  return `${type === "outgoing" ? "To" : "From"} ${AFTER_TO[network] ?? NETWORK_LABEL[network]}`;
}

export const calls = (n: number) => `${formatCount(n)} ${n === 1 ? "call" : "calls"}`;

// The name of each bar, and what is written under it: a label under each one would not fit.
export function barNames(s: CallsSummary): { name: string; label: string }[] {
  const every = s.period === "hour" ? 3 : s.period === "day" ? 4 : 1;
  return s.bars.map((b, i) => {
    const name = s.period === "week" ? formatDayWAT(b.start) : formatTimeWAT(b.start);
    return { name, label: i % every === 0 ? name : "" };
  });
}
