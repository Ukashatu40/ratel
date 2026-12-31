import { useCurrentUser } from "./useCurrentUser";
import type { AuthUser } from "./authContext";

// What a role may see and do (ADR 0014). The API sends the signed-in person's list with GET /v1/auth/me, and that list
// is what counts. The table below is only for mock mode and for tests that name a role without a list; it mirrors
// services/app/bss_lines/domain/staff.py PERMISSIONS. Every operation is checked again by the API (403).
export type Permission =
  | "read_customers" | "read_lines" | "read_catalogue" | "read_stock" | "read_finance"
  | "view_network" | "read_calls" | "export_calls" | "view_device_location"
  | "create_customer" | "verify_kyc" | "create_line" | "sell_offer" | "activate_line" | "suspend_line" | "terminate_line"
  | "manage_catalogue" | "manage_vouchers" | "manage_stock" | "manage_interconnect" | "grant_data"
  | "read_staff" | "manage_staff";

const READ_ALL: Permission[] = ["read_customers", "read_lines", "read_catalogue", "read_stock", "read_finance"];
const AGENT: Permission[] = [...READ_ALL, "create_customer", "create_line", "sell_offer", "activate_line", "suspend_line"];

export const ROLE_PERMISSIONS: Record<AuthUser["role"], Permission[]> = {
  "Customer Care": AGENT,
  "Super Admin": [...AGENT, "verify_kyc", "terminate_line", "manage_catalogue", "manage_vouchers", "manage_stock", "manage_interconnect", "grant_data", "view_network", "read_calls", "view_device_location", "read_staff", "manage_staff"],
  "Network Operations": ["read_lines", "read_catalogue", "view_network", "read_calls", "view_device_location"],
  Auditor: [...READ_ALL, "read_staff", "read_calls", "export_calls"], // ADR 0023: only an auditor exports calls
  Staff: [], // a role this build does not know: nothing until RatelDesk is updated
};

export const permissionsOf = (user: AuthUser): readonly string[] => user.permissions ?? ROLE_PERMISSIONS[user.role] ?? [];

// can("terminate_line") -> whether the signed-in person may. Hide what they may not do rather than let the API refuse it.
export function useCan(): (permission: Permission) => boolean {
  const held = permissionsOf(useCurrentUser());
  return (permission) => held.includes(permission);
}
