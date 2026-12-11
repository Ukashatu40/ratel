// GET /v1/network as the contract has it (contracts/openapi.yaml NetworkView, snake_case), mapped to the screen's types.
import type { HostName, NetworkView } from "./types";

export interface WireNetwork {
  generated_at: number;
  hosts: { host: HostName; reported_at: number | null; stale: boolean; services: { name: string; state: string }[] }[];
  enbs: { address: string; site: string | null; up: boolean | null; since: number | null; last_seen: number | null }[];
  counters: Record<string, number | null>;
  volte_drop?: { from_count: number; lowest: number; since: number } | null;
}

export const networkFromWire = (w: WireNetwork): NetworkView => ({
  generatedAt: w.generated_at,
  hosts: w.hosts.map((h) => ({ host: h.host, reportedAt: h.reported_at, stale: h.stale, services: h.services })),
  enbs: w.enbs.map((e) => ({ address: e.address, site: e.site, up: e.up, since: e.since, lastSeen: e.last_seen })),
  counters: w.counters,
  volteDrop: w.volte_drop ? { fromCount: w.volte_drop.from_count, lowest: w.volte_drop.lowest, since: w.volte_drop.since } : null,
});
