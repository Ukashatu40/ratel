import { FREE_SIM_LIMIT } from "./types";
import { matchesSim } from "./pairing";
import * as real from "./realApi";
import * as mock from "./mock";
import type { FirstPlanStatus, CreatedLine, CreateLineRequest, Customer, FreeSim, NewCustomer, Plan, Purchase, Wallet, NumberStanding } from "./types";
import { getNumbers } from "../stock/api";

// With VITE_USE_MOCK=true these return fixture data. Otherwise they call the API, with the paths and shapes of
// contracts/openapi.yaml (realApi.ts and contract.ts). Only these three files know the difference.
export const isMock = () => import.meta.env.MODE === "test" || import.meta.env.VITE_USE_MOCK === "true";

export const searchCustomers = (q: string): Promise<Customer[]> => (isMock() ? mock.mockSearchCustomers(q) : real.searchCustomers(q));
export const createCustomer = (input: NewCustomer, idempotencyKey: string): Promise<Customer> =>
  isMock() ? mock.mockCreateCustomer(input) : real.createCustomer(input, idempotencyKey);
export const getFreeSims = (suffix = ""): Promise<FreeSim[]> => isMock()
  ? Promise.resolve(mock.mockSims.filter((s) => matchesSim(s, suffix)).slice(0, FREE_SIM_LIMIT))
  : real.getFreeSims(suffix);
// Numbers are found through the number inventory, which searches the whole stock on the server (GET
// /v1/stock/numbers/inventory): one exact number's standing, or the free numbers that hold some digits.
export const numberStanding = async (msisdn: string): Promise<NumberStanding> =>
  (await getNumbers({ q: msisdn, tab: "all", page: 1, pageSize: 10 })).items.find((n) => n.msisdn === msisdn)?.state ?? "not_in_stock";
// The inventory reads a leading 0 as the start of a whole number (0806...), so it is dropped from part of a number:
// "0152" finds every free number that holds 152.
export const searchFreeNumbers = async (digits: string): Promise<string[]> =>
  (await getNumbers({ q: digits.replace(/^0+/, ""), tab: "available", page: 1, pageSize: 8 })).items.map((n) => n.msisdn);
export const getPlansOnSale = (): Promise<Plan[]> => (isMock() ? Promise.resolve(mock.mockPlans) : real.getPlansOnSale());

// A welcome SIM has one staff action. The two server operations are independently retryable.
export const getWelcomePlan = (): Promise<Plan | null> =>
  isMock() ? Promise.resolve(mock.mockWelcomePlan) : real.getWelcomePlan();
export const activateWelcome = (id: number): Promise<CreatedLine> =>
  isMock() ? mock.mockActivateLine(id, true) : real.activateWelcome(id);

export const createLine = (req: CreateLineRequest, idempotencyKey: string): Promise<CreatedLine> =>
  isMock() ? mock.mockCreateLine(req) : real.createLine(req, idempotencyKey);
export const getWallet = (lineId: number): Promise<Wallet> => (isMock() ? mock.mockGetWallet(lineId) : real.getWallet(lineId));
export const buyPlan = (lineId: number, planId: string, idempotencyKey: string): Promise<Purchase> =>
  isMock() ? mock.mockBuyPlan(lineId, planId) : real.buyPlan(lineId, planId, idempotencyKey);
// A later purchase for a line in service: its own plan again, or a bundle (the same operation as the first plan).
export interface OfferToBuy { kind: "plan" | "bundle"; id: string; priceKobo: number; validityDays: number }
export const buyOffer = (lineId: number, offer: OfferToBuy, idempotencyKey: string): Promise<Purchase> =>
  isMock() ? mock.mockBuyOffer(lineId, offer, idempotencyKey) : real.buyOffer(lineId, offer.kind, offer.id, idempotencyKey);
export const activateLine = (lineId: number, idempotencyKey: string): Promise<CreatedLine> =>
  isMock() ? mock.mockActivateLine(lineId) : real.activateLine(lineId, idempotencyKey);
export const getPlan = (planId: string): Promise<Plan | null> => (isMock() ? mock.mockGetPlan(planId) : real.getPlan(planId));

// Check the persisted first sale even after a cashier closes the tab or loses a reply.
export async function firstPlanStatus(line: CreatedLine, plan: Plan): Promise<FirstPlanStatus> {
  return isMock() ? mock.mockFirstPlanStatus(line.lineId) : real.firstPlanStatus(line, plan);
}
