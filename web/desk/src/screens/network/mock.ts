// Mock mode (VITE_USE_MOCK=true): a network with one site down and the voice VM silent. Documentation addresses only.
import type { NetworkView } from "./types";

export const mockNetwork = (now: number): NetworkView => ({
  generatedAt: now,
  hosts: [
    { host: "core-cp", reportedAt: now - 12, stale: false, services: [
      { name: "open5gs-mmed", state: "active" }, { name: "open5gs-smfd", state: "active" }, { name: "open5gs-pcrfd", state: "active" },
      { name: "open5gs-hssd", state: "active" }, { name: "osmo-msc", state: "active" }, { name: "ratel-link", state: "active" },
    ] },
    { host: "core-up", reportedAt: now - 20, stale: false, services: [{ name: "open5gs-upfd", state: "active" }, { name: "ratel-meter", state: "active" }] },
    { host: "voice", reportedAt: now - 600, stale: true, services: [{ name: "container:pcscf", state: "running" }, { name: "container:smsc", state: "exited" }] },
  ],
  enbs: [
    { address: "192.0.2.37", site: "Main", up: true, since: now - 86_400, lastSeen: now - 12 },
    { address: "192.0.2.38", site: "Main", up: true, since: now - 86_400, lastSeen: now - 12 },
    { address: "198.51.100.7", site: "New site", up: false, since: now - 5_400, lastSeen: now - 5_400 },
    { address: "198.51.100.8", site: "New site", up: null, since: null, lastSeen: null },
  ],
  counters: { phones_attached: 4, phones_connected: 1, data_sessions: 7, bearers: 7, mme_sessions: 7, pcrf_rx_peers: 1, volte_registered: null, calls_active: null },
  volteDrop: null,
});
