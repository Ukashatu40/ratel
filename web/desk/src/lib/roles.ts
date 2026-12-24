import type { RoleLabel } from "./authContext";

// The API's roles (ADR 0014) and the names the screens show.
export type RoleCode = "agent" | "admin" | "noc" | "auditor";
export const ROLE_LABEL: Record<RoleCode, Exclude<RoleLabel, "Staff">> = { agent: "Customer Care", admin: "Super Admin", noc: "Network Operations", auditor: "Auditor" };
export const ROLE_CODES = Object.keys(ROLE_LABEL) as RoleCode[];
export const ROLE_HINT: Record<RoleCode, string> = {
  agent: "Registers customers, sells SIMs and plans, and looks after lines.",
  admin: "Everything, including identity decisions, prices, stock and staff accounts.",
  noc: "The Network page, lines and plans. No customer details or money.",
  auditor: "Reads every record and the audit log. Changes nothing.",
};
