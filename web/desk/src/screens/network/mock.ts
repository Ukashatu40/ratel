// Mock mode (VITE_USE_MOCK=true): a network with one site down and the voice VM silent. Documentation addresses only.
import type { CallFilter, CallPeriod, CallsSummary, LiveCalls, NetworkCall, NetworkCallPage, NetworkView } from "./types";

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

// Seven made-up calls, one of each kind; the figures are counted from them, so the page agrees with itself.
const calls = (now: number): NetworkCall[] => [
  { callId: "m7", from: "2347000000150", to: "8030000009", type: "wrong_number", network: null, wrongNumber: "no_zero", startedAt: now - 120, answeredAt: null, endedAt: now - 119, endReason: "unavailable", sipCode: 500 },
  { callId: "m6", from: "2347000000150", to: "2347000000151", type: "on_net", network: null, wrongNumber: null, startedAt: now - 180, answeredAt: now - 174, endedAt: now - 90, endReason: "completed", sipCode: 200 },
  { callId: "m5", from: "2347000000150", to: "2348030000009", type: "outgoing", network: "mtn", wrongNumber: null, startedAt: now - 700, answeredAt: null, endedAt: now - 698, endReason: "failed", sipCode: 503 },
  { callId: "m4", from: "2348020000007", to: "2347000000151", type: "incoming", network: "airtel", wrongNumber: null, startedAt: now - 1300, answeredAt: null, endedAt: now - 1289, endReason: "declined", sipCode: 603 },
  { callId: "m3", from: "2347000000152", to: "2347000000150", type: "on_net", network: null, wrongNumber: null, startedAt: now - 2000, answeredAt: null, endedAt: now - 1992, endReason: "unavailable", sipCode: 408 },
  { callId: "m2", from: "2347000000151", to: "2347000000152", type: "on_net", network: null, wrongNumber: null, startedAt: now - 2500, answeredAt: null, endedAt: now - 2470, endReason: "not_answered", sipCode: 486 },
  { callId: "m1", from: "2347000000151", to: "2347000000150", type: "on_net", network: null, wrongNumber: null, startedAt: now - 3000, answeredAt: null, endedAt: now - 2980, endReason: "cancelled", sipCode: null },
];
const missed = (c: NetworkCall) => c.endReason === "failed" || c.endReason === "unavailable";
const count = (list: NetworkCall[]) => ({ calls: list.length, answered: list.filter((c) => c.answeredAt !== null).length, reached: list.filter((c) => !missed(c)).length, notReached: list.filter(missed).length });

export const mockCallsSummary = (now: number, period: CallPeriod): CallsSummary => {
  const all = calls(now);
  const [step, n] = { hour: [300, 12], day: [3600, 24], week: [86_400, 7] }[period];
  const start = now - (now % step) - (n - 1) * step;
  return {
    generatedAt: now, period, totals: count(all),
    bars: Array.from({ length: n }, (_, i) => {
      const { reached, notReached } = count(all.filter((c) => Math.floor((c.startedAt - start) / step) === i));
      return { start: start + i * step, reached, notReached, mostAtOnce: Math.min(1, reached) };
    }),
    byType: (["on_net", "outgoing", "incoming", "other", "wrong_number"] as const).map((type) => ({ type, mostAtOnce: type === "on_net" ? 1 : 0, ...count(all.filter((c) => c.type === type)) })),
    byNetwork: [...new Set(all.flatMap((c) => c.network ?? []))].map((network) => {
      const of = all.filter((c) => c.network === network);
      return { network, outgoing: count(of.filter((c) => c.type === "outgoing")), incoming: count(of.filter((c) => c.type === "incoming")) };
    }),
    codes: all.filter(missed).map((c) => ({ sipCode: c.sipCode, endReason: c.endReason, calls: 1 })),
    health: { state: "too_few", minutes: 30, calls: 3, notReached: 1 },
    lastRecordAt: now - 40, mostAtOnce: 1,
  };
};

export const mockLiveCalls = (now: number): LiveCalls => ({
  generatedAt: now, reportedAt: now - 25, calls: 2,
  byType: [{ type: "on_net", calls: 1 }, { type: "outgoing", calls: 1 }, { type: "incoming", calls: 0 }, { type: "other", calls: 0 }, { type: "wrong_number", calls: 0 }],
  byNetwork: [{ network: "mtn", outgoing: 1, incoming: 0 }],
  items: [
    { callId: "l2", from: "2347000000150", to: "2348030000009", type: "outgoing", network: "mtn", answeredAt: now - 48 },
    { callId: "l1", from: "2347000000152", to: "2347000000151", type: "on_net", network: null, answeredAt: now - 8080 },
  ],
});

export const mockCalls = (now: number, f: CallFilter): NetworkCallPage => ({
  items: calls(now).filter((c) => (f.endReasons.length === 0 || f.endReasons.some((r) => r === c.endReason)) && (!f.type || c.type === f.type) && (!f.network || c.network === f.network)
    && (!f.number || [c.from, c.to].some((n) => n.endsWith(f.number!.replace(/^0/, ""))))),
  nextCursor: null,
});
