import { apiGet, apiPostForFile, newIdempotencyKey } from "../../lib/api";
import { exportBody, recordPageFromWire, recordQuery, recordsSummaryFromWire, type WireCallRecordPage, type WireRecordsSummary } from "./contract";
import { mockExport, mockRecords, mockRecordsSummary } from "./mock";
import type { CallRecordPage, ExportedFile, RecordFilter, RecordsSummary } from "./types";

// With VITE_USE_MOCK=true these return fixture data. Otherwise they call the API (contract.ts maps the answers).
const isMock = () => import.meta.env.MODE === "test" || import.meta.env.VITE_USE_MOCK === "true";
const seconds = () => Math.floor(Date.now() / 1000);

export async function getCallRecords(filter: RecordFilter, cursor: string | null): Promise<CallRecordPage> {
  if (isMock()) return mockRecords(seconds(), filter);
  return recordPageFromWire(await apiGet<WireCallRecordPage>(`/v1/network/call-records?${recordQuery(filter, cursor)}`));
}

export async function getRecordsSummary(filter: RecordFilter): Promise<RecordsSummary> {
  if (isMock()) return mockRecordsSummary(seconds(), filter);
  return recordsSummaryFromWire(await apiGet<WireRecordsSummary>(`/v1/network/call-records/summary?${recordQuery(filter)}`));
}

// The whole search as one CSV file (bss_export_call_records). Auditors only. The API finishes the file and writes the
// export, with the reason, to the audit log before it sends a byte; it says the row count and the checksum in headers.
export async function exportCallRecords(filter: RecordFilter, reason: string): Promise<ExportedFile> {
  const days = filter.firstDay === filter.lastDay ? filter.firstDay : `${filter.firstDay}-to-${filter.lastDay}`;
  const name = `ratelplus-call-records-${days}.csv`;
  if (isMock()) {
    const made = mockExport(seconds(), filter);
    return { blob: new Blob([made.text], { type: "text/csv" }), name, rows: made.rows, sha256: null };
  }
  const { blob, headers } = await apiPostForFile("/v1/network/call-records/export", exportBody(filter, reason), newIdempotencyKey());
  const rows = Number(headers.get("X-Ratel-Rows"));
  return { blob, name, rows: headers.has("X-Ratel-Rows") && Number.isInteger(rows) ? rows : null, sha256: headers.get("X-Ratel-Sha256") };
}
