import * as mock from "./mock";
import * as real from "./realApi";
import type { CallsPage, GrantChoice, GrantReceipt, HistoryEntry, LineDetail, NetworkCheck, UsagePage } from "./types";

// With VITE_USE_MOCK=true these return fixture data. Otherwise they call the API (realApi.ts, contract.ts).
// `key` is the line's id from the address. (The mock also accepts an IMSI, for the screens that still link by IMSI.)
export const isMock = () => import.meta.env.MODE === "test" || import.meta.env.VITE_USE_MOCK === "true";

export const getLine = (key: string): Promise<LineDetail> => (isMock() ? mock.mockGetLine(key) : real.getLine(key));
export const getUsage = (key: string, cursor: string | null): Promise<UsagePage> => (isMock() ? mock.mockGetUsage(key, cursor) : real.getUsage(key, cursor));
export const getNetwork = (key: string): Promise<NetworkCheck> => (isMock() ? mock.mockGetNetwork(key) : real.getNetwork(key));
export const getHistory = (key: string): Promise<HistoryEntry[]> => (isMock() ? mock.mockGetHistory(key) : real.getHistory(key));

// `msisdn` is the line's own number (the page has it already), so the mapper can tell outgoing from incoming.
export const getCalls = (key: string, msisdn: string, cursor: string | null): Promise<CallsPage> =>
  isMock() ? mock.mockGetCalls(key, cursor) : real.getCalls(key, msisdn, cursor);
export const setRouterMode = (key: string, enabled: boolean, idempotencyKey: string): Promise<void> =>
  isMock() ? mock.mockSetRouterMode(key, enabled) : real.setRouterMode(key, enabled, idempotencyKey);
export const changePlan = (key: string, planId: string, idempotencyKey: string): Promise<void> =>
  isMock() ? mock.mockChangePlan(key, planId) : real.changePlan(key, planId, idempotencyKey);


export const getReceipts = (key: string, filters: real.ReceiptFilters, before: number | null): Promise<real.ReceiptPage> =>
  isMock() ? Promise.resolve({ records: [], next_before: null }) : real.getReceipts(key, filters, before);


export const getRenewal = (key: string): Promise<real.Renewal> =>
  isMock() ? mock.mockRenewal(key) : real.getRenewal(key);
export const setRenewal = (key: string, quote: real.Renewal, id: string): Promise<real.Renewal> =>
  isMock() ? mock.mockRenewal(key, quote) : real.setRenewal(key, quote, id);

export const getInterconnect = (key: string) =>
  isMock() ? mock.mockInterconnect(key) : real.getInterconnect(key);
export const setInterconnect = (key: string, choice: real.Interconnect, id: string) =>
  isMock() ? mock.mockInterconnect(key, choice) : real.setInterconnect(key, choice, id);

export const grantData = (key: string, choice: GrantChoice, id: string): Promise<GrantReceipt> =>
  isMock() ? mock.mockGrantData(key, choice, id) : real.grantData(key, choice, id);
