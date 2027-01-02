// GET /v1/network as the contract has it (contracts/openapi.yaml NetworkView, snake_case), mapped to the screen's types.
import type { CallNetwork, CallPeriod, CallsSummary, CallTotals, CallType, HostName, LiveCalls, NetworkCallPage, NetworkView, WrongNumber } from "./types";

export interface WireNetwork {
  generated_at: number;
  hosts: { host: HostName; reported_at: number | null; stale: boolean; services: { name: string; state: string }[] }[];
  enbs: { address: string; site: string | null; up: boolean | null; since: number | null; last_seen: number | null }[];
  counters: Record<string, number | null>;
  volte_drop?: { from_count: number; lowest: number; since: number } | null;
}

export const networkFromWire = (w: WireNetwork): NetworkView => ({
  generatedAt: w.generated_at,
  hosts: w.hosts.map((h) => ({ host: h.host, reportedAt: h.reported_at, stale: h.stale, services: h.services })),
  enbs: w.enbs.map((e) => ({ address: e.address, site: e.site, up: e.up, since: e.since, lastSeen: e.last_seen })),
  counters: w.counters,
  volteDrop: w.volte_drop ? { fromCount: w.volte_drop.from_count, lowest: w.volte_drop.lowest, since: w.volte_drop.since } : null,
});

// GET /v1/network/calls/summary and /v1/network/calls (NetworkCallsSummary, NetworkCallPage).
interface WireTotals { calls: number; answered: number; reached: number; not_reached: number }
export interface WireCallsSummary {
  generated_at: number; period: CallPeriod; start: number; totals: WireTotals;
  bars: { start: number; reached: number; not_reached: number; most_at_once: number }[];
  by_type: (WireTotals & { type: CallType; most_at_once: number })[];
  by_network: { network: CallNetwork; outgoing: WireTotals; incoming: WireTotals }[];
  codes: { sip_code: number | null; end_reason: string; calls: number }[];
  health: { state: CallsSummary["health"]["state"]; minutes: number; calls: number; not_reached: number };
  last_record_at: number | null; most_at_once: number;
}
export interface WireCallPage {
  records: { call_id: string; from_msisdn: string; to_msisdn: string; type: CallType; started_at: number; answered_at: number | null; ended_at: number; end_reason: string; sip_code: number | null; network: CallNetwork | null; wrong_number: WrongNumber | null }[];
  next_cursor: string | null;
}

const totals = (w: WireTotals): CallTotals => ({ calls: w.calls, answered: w.answered, reached: w.reached, notReached: w.not_reached });

export const callsSummaryFromWire = (w: WireCallsSummary): CallsSummary => ({
  generatedAt: w.generated_at, period: w.period, totals: totals(w.totals),
  bars: w.bars.map((b) => ({ start: b.start, reached: b.reached, notReached: b.not_reached, mostAtOnce: b.most_at_once })),
  byType: w.by_type.map((t) => ({ type: t.type, mostAtOnce: t.most_at_once, ...totals(t) })),
  byNetwork: w.by_network.map((n) => ({ network: n.network, outgoing: totals(n.outgoing), incoming: totals(n.incoming) })),
  codes: w.codes.map((c) => ({ sipCode: c.sip_code, endReason: c.end_reason, calls: c.calls })),
  health: { state: w.health.state, minutes: w.health.minutes, calls: w.health.calls, notReached: w.health.not_reached },
  lastRecordAt: w.last_record_at, mostAtOnce: w.most_at_once,
});

export const callPageFromWire = (w: WireCallPage): NetworkCallPage => ({
  items: w.records.map((r) => ({ callId: r.call_id, from: r.from_msisdn, to: r.to_msisdn, type: r.type, network: r.network, wrongNumber: r.wrong_number, startedAt: r.started_at, answeredAt: r.answered_at, endedAt: r.ended_at, endReason: r.end_reason, sipCode: r.sip_code })),
  nextCursor: w.next_cursor,
});

// GET /v1/network/calls/live (NetworkLiveCalls).
export interface WireLiveCalls {
  generated_at: number; reported_at: number | null; calls: number | null; by_type: { type: CallType; calls: number }[];
  by_network: { network: CallNetwork; outgoing: number; incoming: number }[];
  records: { call_id: string; from_msisdn: string; to_msisdn: string; type: CallType; started_at: number; answered_at: number; network: CallNetwork | null }[];
}
export const liveCallsFromWire = (w: WireLiveCalls): LiveCalls => ({
  generatedAt: w.generated_at, reportedAt: w.reported_at, calls: w.calls, byType: w.by_type, byNetwork: w.by_network,
  items: w.records.map((r) => ({ callId: r.call_id, from: r.from_msisdn, to: r.to_msisdn, type: r.type, network: r.network, answeredAt: r.answered_at })),
});
