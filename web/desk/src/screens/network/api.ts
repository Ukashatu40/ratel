import { apiGet } from "../../lib/api";
import { callPageFromWire, callsSummaryFromWire, networkFromWire, type WireCallPage, type WireCallsSummary, type WireNetwork } from "./contract";
import { mockCalls, mockCallsSummary, mockNetwork } from "./mock";
import type { CallFilter, CallPeriod, CallsSummary, NetworkCallPage, NetworkView } from "./types";

// With VITE_USE_MOCK=true these return fixture data. Otherwise they call the API (contract.ts maps the answers).
const isMock = () => import.meta.env.MODE === "test" || import.meta.env.VITE_USE_MOCK === "true";
const seconds = () => Math.floor(Date.now() / 1000);

export async function getNetwork(): Promise<NetworkView> {
  if (isMock()) return mockNetwork(seconds());
  return networkFromWire(await apiGet<WireNetwork>("/v1/network"));
}

export async function getCallsSummary(period: CallPeriod): Promise<CallsSummary> {
  if (isMock()) return mockCallsSummary(seconds(), period);
  return callsSummaryFromWire(await apiGet<WireCallsSummary>(`/v1/network/calls/summary?period=${period}`));
}

export async function getNetworkCalls(filter: CallFilter, cursor: string | null): Promise<NetworkCallPage> {
  if (isMock()) return mockCalls(seconds(), filter);
  const q = new URLSearchParams({ period: filter.period });
  for (const reason of filter.endReasons) q.append("end_reason", reason);
  if (filter.type) q.set("type", filter.type);
  if (filter.number) q.set("number", filter.number);
  if (cursor) q.set("cursor", cursor);
  return callPageFromWire(await apiGet<WireCallPage>(`/v1/network/calls?${q}`));
}
