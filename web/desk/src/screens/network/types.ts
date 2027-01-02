import type { EndReason } from "../../lib/callResults";

// The Network page (ADR 0014): what core-cp, core-up and the voice VM last reported. Read only.
export type HostName = "core-cp" | "core-up" | "voice";
export interface ServiceState { name: string; state: string }
export interface HostReport { host: HostName; reportedAt: number | null; stale: boolean; services: ServiceState[] }
// up: null when the eNB is named in a site but has never connected.
export interface Enb { address: string; site: string | null; up: boolean | null; since: number | null; lastSeen: number | null }
// Phones lost their registration for calls: the count fell to half or less of the last hour's highest (by 3 or more).
export interface VolteDrop { fromCount: number; lowest: number; since: number }
export interface NetworkView { generatedAt: number; hosts: HostReport[]; enbs: Enb[]; counters: Record<string, number | null>; volteDrop: VolteDrop | null }

// The Calls tab (ADR 0021): finished calls by when they started. "Reached": the network connected the call to the other
// phone, whether or not it was answered.
export type CallPeriod = "hour" | "day" | "week";
export type CallType = "on_net" | "outgoing" | "incoming" | "other" | "wrong_number";
// What one of our customers got wrong in the number they dialled. Null on any other call.
export type WrongNumber = "no_zero" | "too_few_digits" | "too_many_digits";
// The network the other side's number was given to, by its NCC prefix: for reading only, a moved number keeps its first one.
export type CallNetwork = "mtn" | "airtel" | "glo" | "t2" | "ntel" | "smile" | "mafab" | "landline" | "shared" | "other_nigerian" | "international" | "unknown";
export interface CallTotals { calls: number; answered: number; reached: number; notReached: number }
export interface CallsSummary {
  generatedAt: number; period: CallPeriod; totals: CallTotals;
  bars: { start: number; reached: number; notReached: number; mostAtOnce: number }[];
  byType: (CallTotals & { type: CallType; mostAtOnce: number })[];
  byNetwork: { network: CallNetwork; outgoing: CallTotals; incoming: CallTotals }[]; // those with calls, busiest first
  codes: { sipCode: number | null; endReason: string; calls: number }[];
  health: { state: "ok" | "failing" | "too_few"; minutes: number; calls: number; notReached: number };
  lastRecordAt: number | null; // when the newest record reached RatelBSS
  mostAtOnce: number; // the most calls being talked on at one moment (ADR 0022)
}
export interface NetworkCall { callId: string; from: string; to: string; type: CallType; network: CallNetwork | null; wrongNumber: WrongNumber | null; startedAt: number; answeredAt: number | null; endedAt: number; endReason: string; sipCode: number | null }
export interface NetworkCallPage { items: NetworkCall[]; nextCursor: string | null }
export interface CallFilter { period: CallPeriod; endReasons: EndReason[]; type?: CallType; network?: CallNetwork; number?: string }

// The Live calls tab (ADR 0022): answered calls that have not ended. `calls` is null when the voice VM is silent.
export interface LiveCall { callId: string; from: string; to: string; type: CallType; network: CallNetwork | null; answeredAt: number }
export interface LiveCalls { generatedAt: number; reportedAt: number | null; calls: number | null; byType: { type: CallType; calls: number }[]; byNetwork: { network: CallNetwork; outgoing: number; incoming: number }[]; items: LiveCall[] }
