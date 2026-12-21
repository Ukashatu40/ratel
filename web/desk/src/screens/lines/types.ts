import type { LineState } from "../dashboard/types";

export type LineTab = "all" | LineState;

// PRD decision 9 (2026-10-23): every care action carries a reason from a short fixed list plus free text.
export type CareReason = "fraud" | "non_payment" | "customer_request" | "lost_sim" | "other";
export const CARE_REASONS: CareReason[] = ["fraud", "non_payment", "customer_request", "lost_sim", "other"];
export const CARE_REASON_LABEL: Record<CareReason, string> = {
  fraud: "Fraud",
  non_payment: "Non-payment",
  customer_request: "Customer request",
  lost_sim: "Lost SIM",
  other: "Other",
};

// What a care action sends: suspend, reinstate and terminate share it (SuspendLineRequest, ReinstateLineRequest and
// TerminateLineRequest in the contract). The free text is optional and at most 200 characters.
export const REASON_TEXT_MAX = 200;
export interface CarePayload { reason: CareReason; reasonText: string }
export type CareKind = "suspend" | "reinstate" | "terminate";

export interface LineRow {
  lineId: number; // the API's id; the line page is reached by it
  planId: string;
  imsi: string;
  iccid: string;
  msisdn: string;
  customerName: string;
  planName: string;
  state: LineState;
  pendingWelcomeBytes?: number;
  planEndsEpoch: number | null; // Unix seconds, UTC. null until the line is activated
}

export interface LinesQuery { q: string; tab: LineTab; page: number; pageSize: number }
export interface LinesPage { items: LineRow[]; total: number; counts: Record<LineTab, number> }
