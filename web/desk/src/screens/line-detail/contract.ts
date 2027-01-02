import type { LineState } from "../dashboard/types";
import type { WireLine, WirePlan } from "../sell-sim/contract";
import type { EndReason } from "../../lib/callResults";
import type { CallNetwork, WrongNumber } from "../network/types";
import type { CallRecord, CallsPage, HistoryEntry, LineDetail, NetworkCheck, NetworkDifference, UsagePage, UsageRecord } from "./types";

// The wire shapes of the line page (contracts/openapi.yaml) and their mappers. The fixtures in
// tests/fixtures/contract (LineHistory, LineUsageList) are checked against the contract and against these.

export interface WireHistoryEntry { at: number; from_state: LineState; to_state: LineState; actor: string; reason: string }
export interface WireLineHistory { entries: WireHistoryEntry[]; total: number }
export interface WireUsageRecord { period_start: number; period_end: number; bytes_up: number; bytes_down: number; rated: boolean }
export interface WireLineUsageList { records: WireUsageRecord[]; next_cursor: string | null }

export interface WireCallRecord { call_id: string; from_msisdn: string; to_msisdn: string; started_at: number; answered_at: number | null; ended_at: number; end_reason: EndReason; network: CallNetwork | null; wrong_number: WrongNumber | null }
export interface WireCallList { records: WireCallRecord[]; next_cursor: string | null }

// The line is the caller or the callee; the record does not say which, so it is told by comparing with the line's own number.
export const callFromWire = (c: WireCallRecord, ownMsisdn: string): CallRecord => {
  const outgoing = c.from_msisdn === ownMsisdn;
  return {
    callId: c.call_id, direction: outgoing ? "outgoing" : "incoming", number: outgoing ? c.to_msisdn : c.from_msisdn, network: c.network, wrongNumber: c.wrong_number,
    startedAt: c.started_at, answeredAt: c.answered_at, endedAt: c.ended_at, endReason: c.end_reason,
  };
};
export const callsFromWire = (l: WireCallList, ownMsisdn: string): CallsPage => ({ items: l.records.map((c) => callFromWire(c, ownMsisdn)), nextCursor: l.next_cursor });

export const historyFromWire = (h: WireLineHistory): HistoryEntry[] =>
  h.entries.map((e) => ({ at: e.at, from: e.from_state, to: e.to_state, actor: e.actor, reason: e.reason }));

export const usageRecordFromWire = (r: WireUsageRecord): UsageRecord => ({
  periodStart: r.period_start, periodEnd: r.period_end, bytesUp: r.bytes_up, bytesDown: r.bytes_down, rated: r.rated,
});
export const usageFromWire = (u: WireLineUsageList): UsagePage => ({ items: u.records.map(usageRecordFromWire), nextCursor: u.next_cursor });

const DAY = 86400;
const WAT_OFFSET = 3600; // West Africa Time is UTC+1 all year: a day for the page is a WAT day
const watDate = (epoch: number) => new Date((epoch + WAT_OFFSET) * 1000).toISOString().slice(0, 10);

export interface WireAllowanceBucket { bucket_id: number; source_kind: "plan" | "bundle"; name: string | null; data_bytes_total: number; data_bytes_used: number; valid_from: number; valid_to: number }
export interface WireLineAllowance {
  line_id: number; data_bytes_total: number; data_bytes_used: number; data_bytes_left: number;
  valid_to: number | null; last_ended_at: number | null; buckets: WireAllowanceBucket[];
}
export interface WireLineNetworkCheck {
  line_id: number; status: NetworkCheck["status"]; msisdn: string | null; apns: string[]; ue_ip: string | null;
  speed_ul_mbps: number | null; speed_dl_mbps: number | null; matches: boolean; differences: NetworkDifference[]; checked_at: number;
}

export const networkFromWire = (n: WireLineNetworkCheck): NetworkCheck => ({
  status: n.status, ueIp: n.ue_ip, apns: n.apns, speedUlMbps: n.speed_ul_mbps, speedDlMbps: n.speed_dl_mbps,
  matches: n.matches, differences: n.differences, checkedAt: n.checked_at,
});

// The line page from what the API gives: the line, its customer's name, its plan, its allowance and its usage records.
// The allowance is RatelBSS's own (its buckets), so "used" is what the rating job has taken, not an estimate.
export function buildLineDetail(line: WireLine, customerName: string, plan: WirePlan | undefined, allowance: WireLineAllowance, usage: WireUsageRecord[], now: number): LineDetail {
  const perDay = new Map<string, number>();
  usage.forEach((r) => perDay.set(watDate(r.period_start), (perDay.get(watDate(r.period_start)) ?? 0) + r.bytes_up + r.bytes_down));
  return {
    lineId: line.line_id, planId: String(line.plan_id), imsi: line.imsi, iccid: line.iccid, msisdn: line.msisdn, state: line.state,
    customerId: String(line.customer_id), customerName, planName: plan?.name ?? `Plan ${line.plan_id}`,
    planEndsEpoch: allowance.valid_to, allowanceEndedEpoch: allowance.last_ended_at,
    allowanceTotalBytes: allowance.data_bytes_total, allowanceUsedBytes: allowance.data_bytes_used,
    buckets: allowance.buckets.map((b) => ({
      bucketId: b.bucket_id, kind: b.source_kind, name: b.name, totalBytes: b.data_bytes_total, usedBytes: b.data_bytes_used, validFrom: b.valid_from, validTo: b.valid_to,
    })),
    speedUlMbps: plan?.speed_ul_mbps ?? 0, speedDlMbps: plan?.speed_dl_mbps ?? 0,
    routerDevice: line.router_device ?? false,
    ...(line.pending_welcome_bytes ? { pendingWelcomeBytes: line.pending_welcome_bytes } : {}),
    dailyUsage: Array.from({ length: 7 }, (_, i) => {
      const date = watDate(now - (6 - i) * DAY);
      return { date, bytes: perDay.get(date) ?? 0 };
    }),
  };
}
