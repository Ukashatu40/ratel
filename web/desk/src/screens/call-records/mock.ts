// Mock mode (VITE_USE_MOCK=true): a few made-up calls through two made-up carriers. The figures are counted from the
// calls, so the page agrees with itself. Documentation numbers only.
import type { CallRecord, CallRecordPage, RecordFilter, RecordsSummary, RouteSummary, RouteTotals } from "./types";

const OURS = "2347000000150", OURS2 = "2347000000151", OTHER = "2348030000009", OTHER2 = "2348050000007";
const call = (callId: string, from: string, to: string, type: CallRecord["type"], ago: number, talk: number | null, endReason: string, sipCode: number | null,
  attempts: CallRecord["attempts"], rate: number | null): CallRecord => ({
  callId, from, to, type, wrongNumber: type === "wrong_number" ? "too_few_digits" : null, network: type === "on_net" || type === "wrong_number" ? null : [from, to].includes(OTHER) ? "mtn" : "glo", startedAt: ago, answeredAt: talk === null ? null : ago + 6, endedAt: ago + 6 + (talk ?? 0), endReason, sipCode,
  route: attempts.at(-1)?.carrier ?? null, attempts, seconds: talk ?? 0,
  rateKoboPerMin: rate, ratedKobo: rate === null ? null : Math.ceil(((talk ?? 0) * rate) / 60), tariffRevision: rate ? 5 : null, chargedKobo: null,
});
const calls = (now: number): CallRecord[] => [
  call("r9", OURS2, "0803000000", "wrong_number", now - 200, null, "unavailable", 500, [], 800),
  call("r8", OURS, OTHER, "outgoing", now - 300, 61, "completed", 200, [{ carrier: "ALPHA", sipCode: 200 }], null),
  call("r7", OURS, OURS2, "on_net", now - 900, 184, "completed", 200, [], 300),
  call("r6", OURS2, OTHER2, "outgoing", now - 1500, null, "unavailable", 500, [{ carrier: "ALPHA", sipCode: 503 }], 800),
  call("r5", OTHER, OURS, "incoming", now - 2400, 95, "completed", 200, [{ carrier: "BRAVO", sipCode: null }], 0),
  call("r4", OURS, OTHER, "outgoing", now - 3300, 412, "completed", 200, [{ carrier: "ALPHA", sipCode: 200 }], 800),
  call("r3", OURS, OTHER2, "outgoing", now - 4000, null, "unavailable", 500, [{ carrier: "ALPHA", sipCode: 503 }], 800),
  call("r2", OURS2, OTHER, "outgoing", now - 5200, null, "not_answered", 480, [{ carrier: "ALPHA", sipCode: 480 }], 800),
  call("r1", OTHER2, OURS2, "incoming", now - 6100, null, "declined", 603, [{ carrier: "ALPHA", sipCode: null }], 0),
];

const matches = (c: CallRecord, f: RecordFilter) =>
  (f.endReasons.length === 0 || f.endReasons.some((r) => r === c.endReason)) && (!f.type || c.type === f.type) && (!f.network || c.network === f.network)
  && (!f.route || (f.route === "none" ? c.route === null : c.route === f.route))
  && (!f.number || [c.from, c.to].some((n) => n.endsWith(f.number!.replace(/^0/, ""))))
  && (!f.prefix || [c.from, c.to].some((n) => n.startsWith(f.prefix!.replace(/^0/, "234"))));

const totals = (list: CallRecord[]): RouteTotals => ({
  calls: list.length, answered: list.filter((c) => c.answeredAt !== null).length, seconds: list.reduce((n, c) => n + c.seconds, 0),
  ratedKobo: list.reduce((n, c) => n + (c.ratedKobo ?? 0), 0), unrated: list.filter((c) => c.ratedKobo === null).length,
});

export const mockRecords = (now: number, f: RecordFilter): CallRecordPage => ({ items: calls(now).filter((c) => matches(c, f)), nextCursor: null });

export const mockRecordsSummary = (now: number, f: RecordFilter): RecordsSummary => {
  const found = calls(now).filter((c) => matches(c, f));
  const names = [...new Set(found.map((c) => c.route))].sort((a, b) => (a === null ? 1 : b === null ? -1 : a.localeCompare(b)));
  const routes: RouteSummary[] = names.map((route) => {
    const of = found.filter((c) => c.route === route);
    const ended = new Map<string, RouteSummary["outcomes"][number]>();
    for (const c of of.filter((x) => x.answeredAt === null)) {
      const carrierCode = c.attempts.at(-1)?.sipCode ?? null;
      const key = `${carrierCode}-${c.sipCode}-${c.endReason}`;
      ended.set(key, { carrierCode, sipCode: c.sipCode, endReason: c.endReason, calls: (ended.get(key)?.calls ?? 0) + 1 });
    }
    return { route, ...totals(of), outcomes: [...ended.values()].sort((a, b) => b.calls - a.calls).slice(0, 3) };
  });
  return { generatedAt: now, firstDay: f.firstDay, lastDay: f.lastDay, totals: totals(found), routes };
};

export const mockExport = (now: number, f: RecordFilter): { text: string; rows: number } => {
  const found = calls(now).filter((c) => matches(c, f)).reverse();
  return { text: ["call_id", ...found.map((c) => c.callId), `#rows,${found.length}`].join("\r\n") + "\r\n", rows: found.length };
};
