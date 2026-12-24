import type { RoleCode } from "../../lib/roles";

export interface StaffMember {
  id: number;
  name: string;
  email: string; // the sign-in name, fixed once the account exists
  role: RoleCode;
  active: boolean;
  setupPending: boolean; // has not chosen a password yet
  lockedUntil: number | null; // Unix seconds, UTC, like every time here
  lastSignInAt: number | null;
}
export interface NewStaff { name: string; email: string; role: RoleCode }
export interface AccessChange { role?: RoleCode; active?: boolean; reason: string } // only what changes
// `code` is shown once and never kept. It is null when the server had already answered this same request.
export interface SetupCode { member: StaffMember; code: string | null; expiresAt: number | null }

export const AREAS = ["staff", "customer", "line", "catalogue", "voucher", "stock", "report"] as const;
export type Area = (typeof AREAS)[number];
export const ACTOR_KINDS = ["staff", "system", "customer"] as const;
export type ActorKind = (typeof ACTOR_KINDS)[number];

export interface AuditFilter { area?: Area; actorKind?: ActorKind; staffId?: number; from?: number; to?: number }
export interface AuditEntry { id: string; at: number; area: Area; action: string; actor: string; target: string; href: string | null; reason: string; detail: string | null }
export interface AuditPage { items: AuditEntry[]; nextCursor: string | null }
