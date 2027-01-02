import type { EndReason } from "../../lib/callResults";
import type { CallNetwork, WrongNumber } from "../network/types";
import type { LineState } from "../dashboard/types";

// One allowance bucket (a plan period or a bundle), valid now or still to come.
export interface AllowanceBucket { bucketId: number; kind: "plan" | "bundle"; name: string | null; totalBytes: number; usedBytes: number; validFrom: number; validTo: number }

export interface LineDetail {
  lineId: number;
  planId: string;
  imsi: string;
  iccid: string;
  msisdn: string;
  state: LineState;
  pendingWelcomeBytes?: number;
  customerId: string;
  customerName: string;
  planName: string;
  // The allowance, from RatelBSS's buckets (GET /v1/lines/{id}/allowance): what the rating job uses.
  planEndsEpoch: number | null;       // Unix seconds, UTC: the latest end among buckets valid now; null when none is
  allowanceEndedEpoch: number | null; // when the last bucket that has ended did, for a line with nothing valid now
  allowanceTotalBytes: number;        // buckets valid now, used-up ones included
  allowanceUsedBytes: number;         // rated so far: usage not rated yet is not in it
  buckets: AllowanceBucket[];         // valid now or still to come, soonest end first
  speedUlMbps: number;                // the plan's speeds, as sold
  speedDlMbps: number;
  routerDevice: boolean;              // a desk phone with WiFi (router mode, ADR 0019)
  dailyUsage: { date: string; bytes: number }[];       // last 7 days, oldest first, date as YYYY-MM-DD
}

// What does not agree between RatelBSS and RatelLink (contract `LineNetworkCheck`).
export type NetworkDifference = "not_in_service" | "in_service" | "number" | "no_calls" | "internet_on" | "internet_off" | "speeds";

// RatelLink's view of the line next to what RatelBSS expects (GET /v1/lines/{id}/network). Read on its own, so a
// RatelLink that does not answer leaves the rest of the page working.
export interface NetworkCheck {
  status: "provisioned" | "active" | "barred" | "unknown"; // unknown: RatelLink has never heard of the SIM
  ueIp: string | null;
  apns: string[];
  speedUlMbps: number | null;
  speedDlMbps: number | null;
  matches: boolean;
  differences: NetworkDifference[];
  checkedAt: number;
}

export interface UsageRecord { periodStart: number; periodEnd: number; bytesUp: number; bytesDown: number; rated: boolean }
// Newest first. nextCursor is opaque: send it back unchanged to get the older records.
export interface UsagePage { items: UsageRecord[]; nextCursor: string | null }

export interface CallRecord {
  callId: string;
  direction: "outgoing" | "incoming";  // from the line's own number: it is the caller or the callee
  number: string;                      // the other party, as stored (234 and ten digits when the agent knew the form)
  network: CallNetwork | null;         // the one that number was given to; null = ours, a short code or a wrong number
  wrongNumber: WrongNumber | null;     // what was wrong with it; null = nothing known to be
  startedAt: number;                   // the INVITE arrived: the ring time is answeredAt (or endedAt) less this
  answeredAt: number | null;           // null = never answered
  endedAt: number;
  endReason: EndReason;
}

export interface CallsPage { items: CallRecord[]; nextCursor: string | null }

export interface HistoryEntry { at: number; from: LineState | null; to: LineState; actor: string; reason: string }

export type GrantReason = "goodwill" | "service_recovery" | "promotion" | "testing";
export interface GrantChoice { bundleId: string; name: string; dataBytes: number; validityDays: number; reason: GrantReason }
export interface GrantReceipt { bucket_id: number; name: string; data_bytes: number; valid_to: number; replayed: boolean }
