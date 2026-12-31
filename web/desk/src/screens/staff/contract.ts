import type { RoleCode } from "../../lib/roles";
import type { AccessChange, ActorKind, Area, AuditEntry, AuditFilter, AuditPage, NewStaff, SetupCode, StaffMember } from "./types";

// The wire shapes of Staff & Audit (contracts/openapi.yaml, ADR 0020) and their mappers. The examples in
// tests/fixtures/contract (StaffList, StaffWithSetupCode, AuditPage) are checked against the contract.
export interface WireStaff { staff_id: number; email: string; name: string; role: RoleCode; active: boolean; setup_pending: boolean; locked_until: number | null; last_sign_in_at: number | null; created_at: number }
export interface WireSetupCode { staff: WireStaff; setup_code: string | null; setup_code_expires_at: number | null }
export interface WireAuditEntry {
  entry_id: string; at: number; area: Area; action: string; reason: string; detail: string | null;
  actor: { kind: ActorKind; staff_id: number | null; name: string };
  target: { type: string; id: number | null };
}
export interface WireAuditPage { items: WireAuditEntry[]; next_cursor: string | null }

export const staffFromWire = (s: WireStaff): StaffMember => ({
  id: s.staff_id, name: s.name, email: s.email, role: s.role, active: s.active, setupPending: s.setup_pending, lockedUntil: s.locked_until, lastSignInAt: s.last_sign_in_at,
});
export const setupCodeFromWire = (w: WireSetupCode): SetupCode => ({ member: staffFromWire(w.staff), code: w.setup_code, expiresAt: w.setup_code_expires_at });

export const toWireNewStaff = (n: NewStaff, password: string) => ({ name: n.name.trim(), email: n.email.trim(), role: n.role, current_password: password });
export const toWireAccess = (c: AccessChange, password: string) => ({
  ...(c.role === undefined ? {} : { role: c.role }), ...(c.active === undefined ? {} : { active: c.active }), reason: c.reason.trim(), current_password: password,
});

const TARGET_LABEL: Record<string, string> = {
  staff: "Staff account", customer: "Customer", line: "Line", plan: "Plan", bundle: "Bundle", settings: "Rates and limits", voucher_batch: "Voucher batch", voucher: "Voucher card", stock: "SIM and number stock", report: "NCC KYC report",
};
// Where a target can be opened. That page checks its own permission.
const hrefOf = (type: string, id: number | null): string | null =>
  id === null ? null : type === "line" ? `/lines/${id}` : type === "customer" ? `/customers?customer=${id}` : null;

const ACTION_LABEL: Record<string, string> = {
  account_created: "Account created", role_changed: "Role changed", account_disabled: "Account disabled", account_enabled: "Account enabled", password_reset: "Password reset", password_set: "Password chosen",
  registered: "Customer registered", kyc_verified: "KYC verified", kyc_rejected: "KYC rejected", nin_checked: "NIN checked with BIA",
  state_changed: "Status changed", line_changed: "Line changed",
  sims_added: "SIMs added to stock", numbers_added: "Numbers added to stock", ncc_kyc_downloaded: "NCC KYC report downloaded",
  call_records_exported: "Call records exported",
};
// An action this build does not know is still readable: "retire_plan" -> "Retire plan".
const actionLabel = (action: string) => ACTION_LABEL[action] ?? (action.charAt(0).toUpperCase() + action.slice(1)).replaceAll("_", " ");
const actorName = (a: WireAuditEntry["actor"]) =>
  a.kind === "customer" ? `Customer (${a.name.replace("selfcare:", "").toUpperCase()})` : a.kind === "system" ? `System (${a.name.replace("system:", "")})` : a.name;

export const auditFromWire = (w: WireAuditPage): AuditPage => ({
  nextCursor: w.next_cursor,
  items: w.items.map((e): AuditEntry => ({
    id: e.entry_id, at: e.at, area: e.area, action: actionLabel(e.action), actor: actorName(e.actor),
    target: `${TARGET_LABEL[e.target.type] ?? e.target.type}${e.target.id === null ? "" : ` ${e.target.id}`}`,
    href: hrefOf(e.target.type, e.target.id), reason: e.reason, detail: e.detail,
  })),
});

export const auditQuery = (f: AuditFilter, cursor: string | null, limit: number): string => {
  const q = new URLSearchParams({ limit: String(limit) });
  if (f.area) q.set("area", f.area);
  if (f.actorKind) q.set("actor_kind", f.actorKind);
  if (f.staffId) q.set("staff_id", String(f.staffId));
  if (f.from !== undefined) q.set("from", String(f.from));
  if (f.to !== undefined) q.set("to", String(f.to));
  if (cursor) q.set("cursor", cursor);
  return q.toString();
};
