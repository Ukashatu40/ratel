import { matchesSim } from "./pairing";
import type { WireLineAllowance } from "../line-detail/contract";
import { apiGet, apiPost } from "../../lib/api";
import {
  customerFromRow, customerFromWire, lineFromWire, planFromWire, purchaseFromWire, simFromWire, toWireCreateLine, toWireNewCustomer, walletFromWire, wireId,
  type WireCustomer, type WireCustomerRow, type WireLine, type WireLineWallet, type WirePlan, type WirePurchase, type WireSim,
} from "./contract";
import { FREE_SIM_LIMIT, WELCOME_GB, WELCOME_DAYS, type FirstPlanStatus, type CreatedLine, type CreateLineRequest, type Customer, type FreeSim, type NewCustomer, type Plan, type Purchase, type Wallet } from "./types";

// The real calls of the sell journey, to the paths and shapes of contracts/openapi.yaml.

export const searchCustomers = (q: string): Promise<Customer[]> =>
  apiGet<{ customers: WireCustomerRow[] }>(`/v1/customers?${new URLSearchParams({ q, page: "1", page_size: "8" })}`).then((r) => r.customers.map(customerFromRow));

export const createCustomer = (input: NewCustomer, idempotencyKey: string): Promise<Customer> =>
  apiPost<WireCustomer>("/v1/customers", toWireNewCustomer(input), idempotencyKey).then(customerFromWire);

export const getFreeSims = async (suffix = ""): Promise<FreeSim[]> => {
  const query = new URLSearchParams({ limit: String(FREE_SIM_LIMIT) });
  if (suffix) query.set("suffix", suffix);
  const result = await apiGet<{ sims: WireSim[] }>(`/v1/stock/sims?${query}`);
  const sims = result.sims.filter((s) => s.state === "in_stock").map(simFromWire);
  // An older API ignores the suffix. Never offer an unrelated card as a search result.
  if (suffix && sims.some((s) => !matchesSim(s, suffix))) throw new Error("SIM search unavailable");
  return sims;
};

export const getPlansOnSale = (): Promise<Plan[]> =>
  apiGet<{ plans: WirePlan[] }>("/v1/plans").then((r) => r.plans.filter((p) => p.state === "on_sale").map(planFromWire));

export const createLine = async (req: CreateLineRequest, idempotencyKey: string): Promise<CreatedLine> =>
  lineFromWire(await apiPost<WireLine>("/v1/lines", toWireCreateLine(req), idempotencyKey)); // a bad id rejects, it does not throw

export const getWallet = (lineId: number): Promise<Wallet> =>
  apiGet<WireLineWallet>(`/v1/lines/${lineId}/wallet`).then(walletFromWire);

// Missing means a pre-rollout backend. A configured but invalid offer must stop the sale.
export async function getWelcomePlan(): Promise<Plan | null> {
  const { plans, welcome } = await apiGet<{ plans: WirePlan[]; welcome?: { plan_id: number; airtime_kobo: number } | null }>("/v1/plans");
  if (welcome === undefined) return null;
  const plan = plans.find(p => p.plan_id === welcome?.plan_id && p.state === "on_sale");
  if (!plan || welcome?.airtime_kobo !== 50_000 || plan.data_bytes !== WELCOME_GB * 1_000_000_000 || plan.validity_days !== WELCOME_DAYS) {
    throw new Error("Check the registration package with a supervisor.");
  }
  return planFromWire(plan);
}

export const activateWelcome = (lineId: number): Promise<CreatedLine> =>
  apiPost<WireLine>(`/v1/lines/${lineId}/activate`, { welcome: true }, `first-activation-${lineId}`).then(lineFromWire);

// The purchase's identity is its Idempotency-Key: a repeat returns the first purchase and debits nothing more.
export const buyOffer = async (lineId: number, kind: "plan" | "bundle", offerId: string, idempotencyKey: string): Promise<Purchase> =>
  purchaseFromWire(await apiPost<WirePurchase>(`/v1/lines/${lineId}/purchases`, { offer_kind: kind, offer_id: wireId(offerId) }, idempotencyKey));
export const buyPlan = (lineId: number, planId: string, idempotencyKey: string): Promise<Purchase> => buyOffer(lineId, "plan", planId, idempotencyKey);

// The plan's own speeds are used, so the body is empty.
export const activateLine = (lineId: number, idempotencyKey: string): Promise<CreatedLine> =>
  apiPost<WireLine>(`/v1/lines/${lineId}/activate`, {}, idempotencyKey).then(lineFromWire);

// A plan by id, whatever its state (the list gives retired plans too).
export const getPlan = (planId: string): Promise<Plan | null> =>
  apiGet<{ plans: WirePlan[] }>("/v1/plans").then((r) => r.plans.map(planFromWire).find((p) => p.planId === planId) ?? null);

// No purchase or activation if the line changed, KYC is no longer verified or
// the allowance history is ambiguous. Only return a status to the query cache.
export async function firstPlanStatus(line: CreatedLine, plan: Plan): Promise<FirstPlanStatus> {
  const path = `/v1/lines/${line.lineId}`;
  const current = await apiGet<WireLine>(path);
  if (current.line_id !== line.lineId || current.msisdn !== line.msisdn || current.imsi !== line.imsi || String(current.plan_id) !== plan.planId) return "review";
  if (current.state === "active") return "active";
  if (current.state !== "awaiting_activation") return "review";
  const [customer, allowance] = await Promise.all([
    apiGet<WireCustomer>(`/v1/customers/${current.customer_id}`),
    apiGet<WireLineAllowance>(`${path}/allowance`),
  ]);
  if (customer.customer_id !== current.customer_id || customer.blocked !== false || customer.kyc_status !== "verified") return "review";
  if (allowance.line_id !== line.lineId || allowance.last_ended_at !== null) return "review";
  if (allowance.buckets.length === 0 && allowance.data_bytes_total === 0) {
    const offered = (await getPlansOnSale()).find(p => p.planId === plan.planId);
    return offered && offered.priceKobo === plan.priceKobo && offered.priceKobo > 0 ? "unpaid" : "review";
  }
  const [bucket] = allowance.buckets;
  return allowance.buckets.length === 1 && bucket.source_kind === "plan" && bucket.name === plan.name
    && allowance.data_bytes_left > 0 && typeof allowance.valid_to === "number" ? "paid" : "review";
}
