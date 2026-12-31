import { ApiError, apiGet, apiPost } from "../../lib/api";
import { HIDDEN_CUSTOMER } from "../../lib/messages";
import { wireId, type WireCustomer, type WireLine, type WirePlan } from "../sell-sim/contract";
import { buildLineDetail, callsFromWire, historyFromWire, networkFromWire, usageFromWire, type WireCallList, type WireLineAllowance, type WireLineHistory, type WireLineNetworkCheck, type WireLineUsageList, type WireUsageRecord } from "./contract";
import type { CallsPage, GrantChoice, GrantReceipt, HistoryEntry, LineDetail, NetworkCheck, UsagePage } from "./types";

// The real calls of the line page, to the paths and shapes of contracts/openapi.yaml. `key` is the line's id.
const DAY = 86400;
const MAX_PAGES = 20; // 500 records a page: 10,000 records is 34 days of 5-minute intervals

const usageUrl = (id: number, from: number, to: number, cursor?: string | null) =>
  `/v1/lines/${id}/usage?${new URLSearchParams({ from: String(from), to: String(to), ...(cursor ? { cursor } : {}) })}`;

// Every usage record from `from` to `to`, newest first, following the cursor.
async function allUsage(id: number, from: number, to: number): Promise<WireUsageRecord[]> {
  const out: WireUsageRecord[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < MAX_PAGES; page++) {
    const batch: WireLineUsageList = await apiGet<WireLineUsageList>(usageUrl(id, from, to, cursor));
    out.push(...batch.records);
    cursor = batch.next_cursor;
    if (!cursor) break;
  }
  return out;
}

// The line page needs five things the API keeps apart: the line, its customer's name, its plan, its allowance and its usage.
export async function getLine(key: string): Promise<LineDetail> {
  const id = wireId(key);
  const now = Math.floor(Date.now() / 1000);
  const line = await apiGet<WireLine>(`/v1/lines/${id}`);
  // A role without read_customers (network operations, ADR 0014) gets 403 for the customer: show the line without a name.
  const [customer, plans, allowance, usage] = await Promise.all([
    apiGet<WireCustomer>(`/v1/customers/${line.customer_id}`).catch((e: unknown) => {
      if (e instanceof ApiError && e.status === 403) return { name: HIDDEN_CUSTOMER } as Pick<WireCustomer, "name">;
      throw e;
    }),
    apiGet<{ plans: WirePlan[] }>("/v1/plans"),
    apiGet<WireLineAllowance>(`/v1/lines/${id}/allowance`),
    // Before activation there is no usage. After it, the last seven days for the chart.
    line.state === "awaiting_activation" ? Promise.resolve([]) : allUsage(id, now - 7 * DAY, now),
  ]);
  // TODO(contract): /v1/plans lists plans on sale only, so a retired plan's name and speeds are not found here.
  const plan = plans.plans.find((p) => p.plan_id === line.plan_id);
  return buildLineDetail(line, customer.name, plan, allowance, usage, now);
}

// RatelLink's view of the line, compared by bss-app with what the line should have. 503 when RatelLink does not answer.
export const getNetwork = (key: string): Promise<NetworkCheck> =>
  apiGet<WireLineNetworkCheck>(`/v1/lines/${wireId(key)}/network`).then(networkFromWire);

// The last 24 hours of 5-minute records, newest first; a cursor asks for the next older page.
export const getUsage = (key: string, cursor: string | null): Promise<UsagePage> => {
  const now = Math.floor(Date.now() / 1000);
  return apiGet<WireLineUsageList>(usageUrl(wireId(key), now - DAY, now, cursor)).then(usageFromWire);
};

// The last 30 days of the line's calls, newest first (500 a page); a cursor asks for the next older page.
// `msisdn` is the line's own number, which tells outgoing from incoming.
export const getCalls = (key: string, msisdn: string, cursor: string | null): Promise<CallsPage> => {
  const now = Math.floor(Date.now() / 1000);
  const query = new URLSearchParams({ from: String(now - 30 * DAY), to: String(now), ...(cursor ? { cursor } : {}) });
  return apiGet<WireCallList>(`/v1/lines/${wireId(key)}/calls?${query}`).then((l) => callsFromWire(l, msisdn));
};

export const getHistory = (key: string): Promise<HistoryEntry[]> =>
  apiGet<WireLineHistory>(`/v1/lines/${wireId(key)}/history?page=1&page_size=200`).then(historyFromWire);

// Mark the line as a desk phone with WiFi, or not (bss_set_line_router_mode, ADR 0019).
export const setRouterMode = async (key: string, enabled: boolean, idempotencyKey: string): Promise<void> => {
  await apiPost<WireLine>(`/v1/lines/${wireId(key)}/router-mode`, { enabled }, idempotencyKey);
};
// Move the line to another plan on sale (bss_change_line_plan). It buys nothing: the purchase is a separate request.
export const changePlan = async (key: string, planId: string, idempotencyKey: string): Promise<void> => {
  await apiPost<WireLine>(`/v1/lines/${wireId(key)}/plan`, { plan_id: Number(planId) }, idempotencyKey);
};

export interface Receipt {
  reference: string;
  kind: "top_up" | "purchase" | "welcome";
  channel: string;
  created_at: number;
  amount_kobo: number;
  vat_kobo: number;
  balance_before_kobo: number;
  balance_after_kobo: number;
  offer_name: string | null;
  source_kind: "plan" | "bundle" | null;
  data_bytes: number | null;
  valid_from: number | null;
  valid_to: number | null;
  status: string;
}
export interface ReceiptPage { records: Receipt[]; next_before: number | null }
export interface ReceiptFilters { kind: Receipt["kind"] | "all" | "renewal"; q: string; from: string; to: string }

// Date inputs are Lagos calendar days, even for agents working in another time zone.
const midnightWAT = (day: string) => Date.parse(day + "T00:00:00+01:00") / 1000;

export function getReceipts(key: string, { kind, q, from, to }: ReceiptFilters, before: number | null) {
  const params = new URLSearchParams({ kind });
  if (q) params.set("q", q);
  if (from) params.set("start", String(midnightWAT(from)));
  if (to) params.set("end", String(midnightWAT(to) + DAY));
  if (before !== null) params.set("before", String(before));
  return apiGet<ReceiptPage>(`/v1/lines/${wireId(key)}/receipts?${params}`);
}


export interface Renewal {
  plan_id: number;
  name: string;
  price_kobo: number;
  enabled: boolean;
  can_enable: boolean;
  version: number;
}

export const getRenewal = (key: string) => apiGet<Renewal>(`/v1/lines/${wireId(key)}/renewal`);
export const setRenewal = (key: string, quote: Renewal, id: string) =>
  apiPost<Renewal>(`/v1/lines/${wireId(key)}/renewal`, {
    plan_id: quote.plan_id, price_kobo: quote.price_kobo, version: quote.version, enabled: !quote.enabled,
  }, id);

export interface Interconnect {
  enabled: boolean;
  can_enable: boolean;
  version: number;
}

export const getInterconnect = (key: string) => apiGet<Interconnect>(`/v1/lines/${wireId(key)}/interconnect`);
export const setInterconnect = (key: string, choice: Interconnect, id: string) =>
  apiPost<Interconnect>(`/v1/lines/${wireId(key)}/interconnect`, {
    enabled: !choice.enabled, version: choice.version,
  }, id);

export const grantData = (key: string, choice: GrantChoice, id: string): Promise<GrantReceipt> =>
  apiPost<GrantReceipt>("/v1/lines/" + wireId(key) + "/complimentary-bundles", {
    bundle_id: wireId(choice.bundleId), reason: choice.reason, expected_name: choice.name,
    expected_data_bytes: choice.dataBytes, expected_validity_days: choice.validityDays,
  }, id);
