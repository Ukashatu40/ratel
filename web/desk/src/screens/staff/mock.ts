import { ApiError } from "../../lib/api";
import type { RoleCode } from "../../lib/roles";
import type { WireAuditEntry, WireAuditPage, WireSetupCode, WireStaff } from "./contract";

// Practice mode only: invented people and entries, in the contract's own shapes. Any password works except "wrong".
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const now = () => Math.floor(Date.now() / 1000);
const DAY = 86_400;

const person = (staff_id: number, name: string, role: RoleCode, more: Partial<WireStaff> = {}): WireStaff => ({
  staff_id, name, email: `${name.toLowerCase().replaceAll(" ", ".")}@ratelplus.example`, role, active: true, setup_pending: false, locked_until: null, last_sign_in_at: now() - staff_id * 7200, created_at: now() - 90 * DAY, ...more,
});
const staff: WireStaff[] = [
  person(1, "Amina Yusuf", "agent"),
  person(2, "Bashir Aliyu", "agent", { locked_until: now() + 600 }),
  person(3, "Ibrahim Danladi", "admin"),
  person(4, "Khadija Umar", "agent", { active: false, last_sign_in_at: now() - 40 * DAY }),
  person(5, "Ngozi Eze", "auditor", { setup_pending: true, last_sign_in_at: null }),
  person(6, "Tunde Bello", "noc"),
];

const T = (area: WireAuditEntry["area"], action: string, type: string, id: number | null, reason: string, detail: string | null) => ({ area, action, target: { type, id }, reason, detail });
const TEMPLATES = [
  T("line", "state_changed", "line", 100, "Customer request", "active to suspended"), T("customer", "kyc_verified", "customer", 1, "NIN matches the customer's details", null),
  T("catalogue", "create_plan", "plan", 4, "New offer", "price 3,500.00 naira, 5 GB, 30 days"), T("voucher", "locked", "voucher", 12, "Lost card", null),
  T("stock", "sims_added", "stock", null, "", "2,000 added, 0 already in stock"), T("line", "line_changed", "line", 101, "Renewal turned on", null), T("report", "ncc_kyc_downloaded", "report", null, "", "2026-11, 42 rows"),
];
const ACTORS: WireAuditEntry["actor"][] = [
  { kind: "staff", staff_id: 1, name: "Amina Yusuf" }, { kind: "staff", staff_id: 3, name: "Ibrahim Danladi" }, { kind: "customer", staff_id: null, name: "selfcare:ussd" }, { kind: "system", staff_id: null, name: "system:rating-job" },
];
let nextId = 65;
const audit: WireAuditEntry[] = Array.from({ length: 64 }, (_, i) => {
  const entry = TEMPLATES[(i * 3) % TEMPLATES.length];
  return { entry_id: `${entry.area}-${64 - i}`, at: now() - 3600 * (2 + i * 9), actor: ACTORS[i % ACTORS.length], ...entry };
});
const log = (action: string, id: number, reason: string, detail: string | null) =>
  audit.unshift({ entry_id: `staff-${nextId++}`, at: now(), actor: ACTORS[1], ...T("staff", action, "staff", id, reason, detail) });

const check = (password: string) => { if (password === "wrong") throw new ApiError(403, "wrong_password", "Your own password is not right."); };
const find = (id: number) => {
  const found = staff.find((s) => s.staff_id === id);
  if (!found) throw new ApiError(404, "not_found", "No such staff account.");
  return found;
};
const issue = (s: WireStaff): WireSetupCode => ({ staff: { ...s }, setup_code: "0123456789abcdef0123456789abcdef", setup_code_expires_at: now() + DAY });

export async function getStaff(): Promise<WireStaff[]> { await wait(200); return staff.map((s) => ({ ...s })); }

export async function createStaff(b: { name: string; email: string; role: RoleCode; current_password: string }): Promise<WireSetupCode> {
  await wait(300);
  check(b.current_password);
  if (staff.some((s) => s.email === b.email.toLowerCase())) throw new ApiError(409, "conflict", "An account with that email exists already.");
  const made = person(staff.length + 1, b.name, b.role, { email: b.email.toLowerCase(), setup_pending: true, last_sign_in_at: null, created_at: now() });
  staff.push(made);
  log("account_created", made.staff_id, "", b.role);
  return issue(made);
}

export async function setAccess(id: number, b: { role?: RoleCode; active?: boolean; reason: string; current_password: string }): Promise<WireStaff> {
  await wait(300);
  check(b.current_password);
  const s = find(id);
  if (b.role && b.role !== s.role) { log("role_changed", id, b.reason, `${s.role} to ${b.role}`); s.role = b.role; }
  if (b.active !== undefined && b.active !== s.active) { log(b.active ? "account_enabled" : "account_disabled", id, b.reason, null); s.active = b.active; }
  return { ...s };
}

export async function resetPassword(id: number, b: { reason: string; current_password: string }): Promise<WireSetupCode> {
  await wait(300);
  check(b.current_password);
  const s = find(id);
  Object.assign(s, { setup_pending: true, locked_until: null });
  log("password_reset", id, b.reason, null);
  return issue(s);
}

export async function setPassword(): Promise<void> { await wait(300); }

export async function getAudit(q: URLSearchParams): Promise<WireAuditPage> {
  await wait(200);
  const start = Number(q.get("cursor") ?? 0), limit = Number(q.get("limit"));
  const rows = audit.filter((e) =>
    (!q.get("area") || e.area === q.get("area")) && (!q.get("actor_kind") || e.actor.kind === q.get("actor_kind")) && (!q.get("staff_id") || e.actor.staff_id === Number(q.get("staff_id"))) &&
    (!q.get("from") || e.at >= Number(q.get("from"))) && (!q.get("to") || e.at < Number(q.get("to"))));
  return { items: rows.slice(start, start + limit), next_cursor: rows.length > start + limit ? String(start + limit) : null };
}
