import { ApiError } from "../../lib/api";
import { mockFindLine, mockRouterLines } from "../lines/mock";
import { mockPlans } from "../sell-sim/mock";
import type { EndReason } from "../../lib/callResults";
import type { AllowanceBucket, GrantChoice, GrantReceipt, CallRecord, CallsPage, HistoryEntry, LineDetail, NetworkCheck, UsagePage } from "./types";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
// small deterministic random numbers, so the same line always shows the same data
const rng = (seed: number) => () => {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
const PLANS: Record<string, { total: number; ul: number; dl: number }> = {
  "Ratel Week": { total: 3e9, ul: 10, dl: 20 },
  "Weekly 2GB": { total: 2e9, ul: 10, dl: 20 }, "Starter 5GB": { total: 5e9, ul: 10, dl: 20 }, "Family 20GB": { total: 20e9, ul: 20, dl: 40 },
};
const num = (imsi: string) => Number(imsi.slice(-3));
const nowSec = () => Math.floor(Date.now() / 1000);

function need(key: string) {
  const line = mockFindLine(key);
  if (!line) throw new ApiError(404, "line_not_found", "No such line");
  return line;
}

export async function mockGetLine(key: string): Promise<LineDetail> {
  await wait(250);
  const l = need(key), n = num(l.imsi), r = rng(n), p = PLANS[l.planName] ?? PLANS["Starter 5GB"];
  const used = l.state === "out_of_data" ? p.total : l.state === "awaiting_activation" ? 0 : Math.round(p.total * (0.1 + r() * 0.75));
  // Buckets valid now: an active or out-of-data line has its plan period; expired, suspended and the rest have none.
  const current = (l.state === "active" || l.state === "out_of_data") && l.planEndsEpoch !== null;
  const ends = l.planEndsEpoch;
  const extras = [...grants.values()].filter(g => g.lineId === l.lineId && g.bucket.validTo > nowSec()).map(g => g.bucket);
  return {
    lineId: l.lineId, planId: l.planId, imsi: l.imsi, iccid: l.iccid, msisdn: l.msisdn, state: l.state, customerId: `c-${n}`, customerName: l.customerName, planName: l.planName,
    planEndsEpoch: Math.max(current ? ends ?? 0 : 0, ...extras.map(g => g.validTo)) || null, allowanceEndedEpoch: !current && ends !== null && l.state !== "awaiting_activation" ? ends : null,
    allowanceTotalBytes: (current ? p.total : 0) + extras.reduce((total, g) => total + g.totalBytes, 0), allowanceUsedBytes: current ? used : 0,
    buckets: [...(current && ends !== null ? [{ bucketId: n, kind: "plan" as const, name: l.planName, totalBytes: p.total, usedBytes: used, validFrom: ends - 7 * 86400, validTo: ends }] : []), ...extras].sort((a, b) => a.validTo - b.validTo),
    routerDevice: mockRouterLines.has(l.lineId),
    speedUlMbps: p.ul, speedDlMbps: p.dl,
    dailyUsage: Array.from({ length: 7 }, (_, i) => ({ date: new Date(Date.now() - (6 - i) * 86400000).toISOString().slice(0, 10), bytes: Math.round((used / 7) * (0.4 + r() * 1.2)) })),
  };
}

// What RatelLink would say for each state: in service with the internet as the state wants it, or not in service.
export async function mockGetNetwork(key: string): Promise<NetworkCheck> {
  await wait(300);
  const l = need(key), n = num(l.imsi), p = PLANS[l.planName] ?? PLANS["Starter 5GB"];
  const onNetwork = l.state === "active" || l.state === "out_of_data" || l.state === "expired";
  return {
    status: onNetwork ? "active" : "provisioned",
    ueIp: onNetwork ? `10.45.${Math.floor(n / 250)}.${(n % 250) + 2}` : null,
    apns: !onNetwork ? [] : l.state === "active" ? ["ratelplus.net", "ims"] : ["ims"],
    speedUlMbps: onNetwork ? p.ul : null, speedDlMbps: onNetwork ? p.dl : null,
    matches: true, differences: [], checkedAt: nowSec(),
  };
}

export async function mockGetUsage(key: string, cursor: string | null): Promise<UsagePage> {
  await wait(200);
  const line = need(key);
  if (line.state === "awaiting_activation") return { items: [], nextCursor: null }; // no usage before activation
  const n = num(line.imsi), end0 = Math.floor(nowSec() / 300) * 300, total = 288, size = 10; // the last 24 hours
  const offset = cursor ? Number(cursor) : 0;
  const items = [];
  for (let i = offset; i < Math.min(offset + size, total); i++) {
    const r = rng(n * 1000 + i), end = end0 - i * 300;
    items.push({ periodStart: end - 300, periodEnd: end, bytesUp: Math.round(r() * 3_000_000), bytesDown: Math.round(r() * 30_000_000), rated: i >= 2 });
  }
  return { items, nextCursor: offset + size < total ? String(offset + size) : null };
}

export async function mockGetCalls(key: string, cursor: string | null): Promise<CallsPage> {
  await wait(200);
  const line = need(key);
  // PRD VOI-1..4: a deactivated (or terminated) line cannot call or be called.
  if (line.state === "awaiting_activation" || line.state === "terminated" || cursor) return { items: [], nextCursor: null };
  const n = num(line.imsi), now = nowSec();
  const reasons: EndReason[] = ["completed", "not_answered", "completed", "cancelled", "declined", "completed", "unavailable", "completed"];
  const items = Array.from({ length: 8 }, (_, i) => {
    const r = rng(n * 100 + i), start = now - 3600 * (5 + i * 7), reason = reasons[i], answered = reason === "completed", dur = Math.round(20 + r() * 420);
    return {
      callId: `call-${n}-${i}`, direction: i % 2 === 0 ? "outgoing" : "incoming",
      number: `${i % 3 === 0 ? "234803000" : "234700000"}${String(100 + ((n + i * 7) % 137)).padStart(4, "0")}`, network: i % 3 === 0 ? "mtn" : null, wrongNumber: null,
      startedAt: start, answeredAt: answered ? start + 6 : null, endedAt: answered ? start + 6 + dur : start + (reason === "cancelled" ? 40 : 12),
      endReason: reason,
    } as CallRecord;
  });
  const wrong: CallRecord = { callId: `call-${n}-wrong`, direction: "outgoing", number: "0803000000", network: null, wrongNumber: "too_few_digits", startedAt: now - 3600, answeredAt: null, endedAt: now - 3599, endReason: "unavailable" };
  return { items: [wrong, ...items], nextCursor: null };
}

export async function mockGetHistory(key: string): Promise<HistoryEntry[]> {
  await wait(200);
  const l = need(key), now = nowSec(), h: HistoryEntry[] = [];
  if (l.state === "awaiting_activation") h.push({ at: now - 20 * 3600, from: null, to: "awaiting_activation", actor: "Amina Yusuf", reason: "SIM sold, waiting for KYC" });
  else {
    h.push({ at: now - 40 * 86400, from: "awaiting_activation", to: "active", actor: "Bashir Aliyu", reason: "First plan paid, KYC verified" });
    if (l.state === "out_of_data") h.push({ at: now - 5 * 3600, from: "active", to: "out_of_data", actor: "system", reason: "Allowance used up" });
    if (l.state === "expired") h.push({ at: now - 3 * 86400, from: "active", to: "expired", actor: "system", reason: "Plan validity ended without renewal" });
    if (l.state === "suspended") h.push({ at: now - 2 * 86400, from: "active", to: "suspended", actor: "Amina Yusuf", reason: "Customer request" });
  }
  for (const grant of grants.values()) if (grant.lineId === l.lineId) h.push(grant.audit);
  return h.sort((a, b) => b.at - a.at);
}

export async function mockSetRouterMode(key: string, enabled: boolean): Promise<void> {
  await wait(300);
  const l = need(key);
  if (enabled) mockRouterLines.add(l.lineId); else mockRouterLines.delete(l.lineId);
}

// The line moves to another plan on sale; nothing is bought. The lines list reads the same rows, so it shows there too.
export async function mockChangePlan(key: string, planId: string): Promise<void> {
  await wait(300);
  const l = need(key);
  const plan = mockPlans.find((p) => p.planId === planId);
  if (!plan) throw new ApiError(404, "not_found", "No such plan.");
  renewalChoices.delete(key);
  l.planId = plan.planId;
  l.planName = plan.name;
}


const renewalChoices = new Map<string, import("./realApi").Renewal>();
export async function mockRenewal(key: string, quote?: import("./realApi").Renewal) {
  const line = need(key);
  const plan = mockPlans.find(p => p.planId === line.planId);
  const current = renewalChoices.get(key) ?? {
    plan_id: Number(line.planId), name: line.planName, price_kobo: plan?.priceKobo ?? 0,
    enabled: false, version: 0, can_enable: !!plan,
  };
  if (!quote) return current;
  const updated = { ...current, version: current.version + 1, enabled: !quote.enabled };
  renewalChoices.set(key, updated);
  return updated;
}

const interconnect = new Map<string, import("./realApi").Interconnect>();
export async function mockInterconnect(key: string, choice?: import("./realApi").Interconnect) {
  const line = need(key);
  const current = interconnect.get(key) ?? {
    can_enable: ["active", "out_of_data", "expired"].includes(line.state), enabled: false, version: 0,
  };
  if (!choice) return current;
  if (current.version !== choice.version) throw new Error("Refresh line");
  const next = { ...current, version: current.version + 1, enabled: !choice.enabled };
  interconnect.set(key, next);
  return next;
}

const grants = new Map<string, { lineId: number; bucket: AllowanceBucket; receipt: GrantReceipt; audit: HistoryEntry }>();
export async function mockGrantData(key: string, choice: GrantChoice, id: string): Promise<GrantReceipt> {
  const prior = grants.get(id);
  if (prior) return { ...prior.receipt, replayed: true };
  const line = need(key);
  const at = nowSec(), validTo = at + choice.validityDays * 86400, bucketId = 10000 + grants.size;
  const receipt = { bucket_id: bucketId, name: choice.name, data_bytes: choice.dataBytes, valid_to: validTo, replayed: false };
  const bucket: AllowanceBucket = { bucketId, kind: "bundle", name: choice.name, totalBytes: choice.dataBytes, usedBytes: 0, validFrom: at, validTo };
  const audit = { at, from: line.state, to: line.state, actor: "Super Admin", reason: "Complimentary data · " + choice.name + " · " + choice.reason.replaceAll("_", " ") + " · #" + bucketId };
  grants.set(id, { lineId: line.lineId, bucket, receipt, audit });
  return receipt;
}
