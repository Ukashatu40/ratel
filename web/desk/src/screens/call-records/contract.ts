// GET /v1/network/call-records and /summary, and POST /export, as the contract has them (contracts/openapi.yaml
// CallRecordPage, CallRecordsSummary, CallRecordsExportRequest; snake_case), mapped to the screen's types.
import type { CallNetwork, CallType, WrongNumber } from "../network/types";
import type { CallRecordPage, RecordFilter, RecordsSummary, RouteTotals } from "./types";

export interface WireCallRecordPage {
  records: {
    call_id: string; from_msisdn: string; to_msisdn: string; type: CallType; started_at: number; answered_at: number | null; ended_at: number;
    end_reason: string; sip_code: number | null; route: string | null; attempts: { carrier: string; sip_code: number | null }[]; seconds: number;
    rate_kobo_per_min: number | null; rated_kobo: number | null; tariff_revision: number | null; charged_kobo: number | null; network: CallNetwork | null;
    wrong_number: WrongNumber | null;
  }[];
  next_cursor: string | null;
}
interface WireTotals { calls: number; answered: number; seconds: number; rated_kobo: number; unrated: number }
export interface WireRecordsSummary {
  generated_at: number; first_day: string; last_day: string; totals: WireTotals;
  routes: (WireTotals & { route: string | null; outcomes: { carrier_code: number | null; sip_code: number | null; end_reason: string; calls: number }[] })[];
}

export const recordPageFromWire = (w: WireCallRecordPage): CallRecordPage => ({
  items: w.records.map((r) => ({
    callId: r.call_id, from: r.from_msisdn, to: r.to_msisdn, type: r.type, network: r.network, wrongNumber: r.wrong_number, startedAt: r.started_at, answeredAt: r.answered_at, endedAt: r.ended_at,
    endReason: r.end_reason, sipCode: r.sip_code, route: r.route, attempts: r.attempts.map((a) => ({ carrier: a.carrier, sipCode: a.sip_code })),
    seconds: r.seconds, rateKoboPerMin: r.rate_kobo_per_min, ratedKobo: r.rated_kobo, tariffRevision: r.tariff_revision, chargedKobo: r.charged_kobo,
  })),
  nextCursor: w.next_cursor,
});

const totals = (w: WireTotals): RouteTotals => ({ calls: w.calls, answered: w.answered, seconds: w.seconds, ratedKobo: w.rated_kobo, unrated: w.unrated });

export const recordsSummaryFromWire = (w: WireRecordsSummary): RecordsSummary => ({
  generatedAt: w.generated_at, firstDay: w.first_day, lastDay: w.last_day, totals: totals(w.totals),
  routes: w.routes.map((r) => ({
    route: r.route, ...totals(r),
    outcomes: r.outcomes.map((o) => ({ carrierCode: o.carrier_code, sipCode: o.sip_code, endReason: o.end_reason, calls: o.calls })),
  })),
});

// The two reads take the filters in the address. A number being looked for is personal data, but the API takes it
// there, as the Network page's Calls tab does; it stays out of the browser's own address bar.
export const recordQuery = (f: RecordFilter, cursor?: string | null): string => {
  const q = new URLSearchParams({ first_day: f.firstDay, last_day: f.lastDay });
  for (const reason of f.endReasons) q.append("end_reason", reason);
  if (f.type) q.set("type", f.type);
  if (f.network) q.set("network", f.network);
  if (f.route) q.set("route", f.route);
  if (f.number) q.set("number", f.number);
  if (f.prefix) q.set("prefix", f.prefix);
  if (cursor) q.set("cursor", cursor);
  return q.toString();
};

// The export takes the same filters in its body, with why the file is wanted (CallRecordsExportRequest).
export const exportBody = (f: RecordFilter, reason: string) => ({
  first_day: f.firstDay, last_day: f.lastDay, reason,
  ...(f.endReasons.length > 0 && { end_reason: f.endReasons }),
  ...(f.type && { type: f.type }), ...(f.network && { network: f.network }), ...(f.route && { route: f.route }), ...(f.number && { number: f.number }), ...(f.prefix && { prefix: f.prefix }),
});
