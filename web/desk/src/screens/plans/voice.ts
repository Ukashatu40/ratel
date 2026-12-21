import { apiGet, apiPut } from "../../lib/api";
import { isMock } from "./api";

export type Prices = { onnet: number; offnet: number };
export type Action = "draft" | "approve" | "withdraw";
export type Change = { revision: number; action: Action; reason: string } & Partial<Prices> & { approval_ref?: string; effective_at?: number };
export type Revision = Prices & { revision: number; action: Action; actor: string; reason: string; recorded_at: number; approval_ref: string | null; effective_at: number | null };
export type Overview = Prices & { vat_bps: number; charging_from: number | null; server_time: number; active: Revision | null; history: Revision[] };

export function parseRate(value: string): number | null {
  const parts = /^(\d+)(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!parts) return null;
  const kobo = Number(parts[1]) * 100 + Number((parts[2] ?? "").padEnd(2, "0"));
  return kobo > 0 && kobo <= 2147483647 ? kobo : null;
}

export const callPrice = (rate: number, seconds: number) => Math.ceil(rate * seconds / 60);
export function afterVAT(rate: number, bps: number) {
  const divisor = 10000 + bps;
  return rate - Math.floor((rate * bps + Math.floor(divisor / 2)) / divisor);
}
export const toWATSeconds = (value: string) => Date.parse(value + "+01:00") / 1000;
export function pending(v: Overview) {
  const latest = v.history[0];
  return latest?.action === "draft" || (latest?.action === "approve" && (latest.effective_at ?? 0) > v.server_time) ? latest : null;
}

const path = "/v1/catalogue/voice-tariffs";
const demoHistory: Revision[] = [];
function demo(): Overview {
  const server_time = Math.floor(Date.now() / 1000);
  const active = demoHistory.find((r, i) => r.action === "approve" && r.effective_at !== null && r.effective_at <= server_time && demoHistory[i-1]?.action !== "withdraw") ?? null;
  return { onnet: active?.onnet ?? 1000, offnet: active?.offnet ?? 2000, vat_bps: 750, charging_from: null, server_time, active, history: demoHistory.slice(0, 50) };
}
export async function loadVoice(): Promise<Overview> {
  return isMock() ? demo() : apiGet<Overview>(path);
}
export async function saveVoice(c: Change): Promise<Overview> {
  if (!isMock()) return apiPut<Overview>(path, c);
  const last = demoHistory[0];
  if (c.revision !== (last?.revision ?? 0)) throw new Error("Refresh to see the latest rates.");
  const now = Math.floor(Date.now()/1000);
  demoHistory.unshift({ ...c, revision: c.revision + 1, actor: "Demo admin", recorded_at: now,
    onnet: c.onnet ?? last.onnet, offnet: c.offnet ?? last.offnet, approval_ref: c.approval_ref ?? null,
    effective_at: c.action === "approve" ? c.effective_at ?? now : null });
  return demo();
}
