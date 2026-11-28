import { apiGet } from "../../lib/api";
import { networkFromWire, type WireNetwork } from "./contract";
import { mockNetwork } from "./mock";
import type { NetworkView } from "./types";

// With VITE_USE_MOCK=true this returns fixture data. Otherwise it calls GET /v1/network (contract.ts maps the answer).
export async function getNetwork(): Promise<NetworkView> {
  if (import.meta.env.MODE === "test" || import.meta.env.VITE_USE_MOCK === "true") return mockNetwork(Math.floor(Date.now() / 1000));
  return networkFromWire(await apiGet<WireNetwork>("/v1/network"));
}
