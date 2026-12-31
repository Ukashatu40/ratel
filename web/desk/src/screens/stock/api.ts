import { apiGet, apiPost, apiPostFile } from "../../lib/api";
import {
  batchesFromWire, cardFromWire, numbersFromWire, simBatchesFromWire, simSummaryFromWire,
  type WireBatch, type WireBatches, type WireCard, type WireNumberInventory, type WireSimBatches, type WireSimSummary,
} from "./contract";
import {
  mockAddNumbers, mockAdvanceBatch, mockGetNumbers, mockGetSimBatches, mockGetSimSummary, mockGetStockHistory, mockGetVoucherBatches,
  mockImportSims, mockLockBatch, mockLockCard, mockLookupCard, mockPrintBatch, mockRequestBatch,
} from "./mock";
import type { NumbersPage, NumbersQuery, SimBatch, SimImportRow, SimSummary, StockAdded, StockHistoryEntry, VoucherBatches, VoucherCard } from "./types";

// SIM and number stock are in the contract (desk_sim_stock_summary, desk_list_sim_batches, desk_import_sims,
// desk_number_inventory, desk_import_numbers): ICCID, IMSI and batch only, never a key; keys go to RatelLink directly.
// The voucher operations are in the contract (desk_*_voucher*): batches, the one-time printed sheet, lookup and locks.
// ASSUMED (not in the contract yet, so the History tab is not offered against the real API):
//   GET  /v1/stock/history                 -> StockHistoryEntry[]
// The full card number is sent in a request body (never in a URL) and only the last four digits come back.
const isMock = () => import.meta.env.VITE_USE_MOCK === "true";

export const getSimSummary = async (): Promise<SimSummary> =>
  isMock() ? mockGetSimSummary() : simSummaryFromWire(await apiGet<WireSimSummary>("/v1/stock/sims/summary"));
export const getSimBatches = async (): Promise<SimBatch[]> =>
  isMock() ? mockGetSimBatches() : simBatchesFromWire(await apiGet<WireSimBatches>("/v1/stock/sims/batches"));
export const importSims = (sims: SimImportRow[], key: string): Promise<StockAdded> =>
  isMock() ? mockImportSims(sims) : apiPost<StockAdded>("/v1/stock/sims/import", { sims }, key);

export const getNumbers = async (q: NumbersQuery): Promise<NumbersPage> =>
  isMock() ? mockGetNumbers(q) : numbersFromWire(await apiGet<WireNumberInventory>(`/v1/stock/numbers/inventory?${new URLSearchParams({ q: q.q, state: q.tab, page: String(q.page), page_size: String(q.pageSize) })}`));
export const addNumbers = (numbers: string[], key: string): Promise<StockAdded> =>
  isMock() ? mockAddNumbers(numbers) : apiPost<StockAdded>("/v1/stock/numbers/import", { numbers }, key);

export const getVoucherBatches = async (): Promise<VoucherBatches> =>
  isMock() ? mockGetVoucherBatches() : batchesFromWire(await apiGet<WireBatches>("/v1/voucher-batches"));
export const requestBatch = async (input: { faceValueKobo: number; cardCount: number; reason: string }, key: string): Promise<void> => {
  if (isMock()) return mockRequestBatch(input);
  await apiPost<{ batch: WireBatch }>("/v1/voucher-batches", { face_value_kobo: input.faceValueKobo, card_count: input.cardCount, reason: input.reason }, key);
};
export const advanceBatch = async (batchId: number, to: "approved" | "in_stock" | "on_sale", reason: string, key: string): Promise<void> => {
  if (isMock()) return mockAdvanceBatch(batchId, to);
  await apiPost<WireBatch>(`/v1/voucher-batches/${batchId}/advance`, { state: to, reason }, key);
};
// The sheet holds live PINs and can be fetched once only: it goes straight to the browser's download, nowhere else.
export const printBatch = (batchId: number, key: string): Promise<Blob> =>
  isMock() ? mockPrintBatch(batchId) : apiPostFile(`/v1/voucher-batches/${batchId}/print`, key);
export const lockBatch = async (batchId: number, reason: string, key: string): Promise<void> => {
  if (isMock()) return mockLockBatch(batchId, reason);
  await apiPost<WireBatch>(`/v1/voucher-batches/${batchId}/lock`, { reason }, key);
};
export const lookupCard = async (cardNumber: string): Promise<VoucherCard> =>
  isMock() ? mockLookupCard(cardNumber) : cardFromWire(await apiPost<WireCard>("/v1/vouchers/lookup", { card_number: cardNumber }));
export const lockCard = async (voucherId: number, reason: string, key: string): Promise<void> => {
  if (isMock()) return mockLockCard(voucherId, reason);
  await apiPost<WireCard>(`/v1/vouchers/${voucherId}/lock`, { reason }, key);
};

export const getStockHistory = (): Promise<StockHistoryEntry[]> => (isMock() ? mockGetStockHistory() : apiGet<StockHistoryEntry[]>("/v1/stock/history"));
