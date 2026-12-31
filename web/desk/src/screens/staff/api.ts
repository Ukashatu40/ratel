import { apiGet, apiPost } from "../../lib/api";
import { auditFromWire, auditQuery, setupCodeFromWire, staffFromWire, toWireAccess, toWireNewStaff, type WireAuditPage, type WireSetupCode, type WireStaff } from "./contract";
import * as mock from "./mock";
import type { AccessChange, AuditFilter, AuditPage, NewStaff, SetupCode, StaffMember } from "./types";

// Staff & Audit (ADR 0020). Every change carries the admin's own password, which is never stored, cached or put in an
// address. A wrong one is ApiError 403 "wrong_password".
const isMock = () => import.meta.env.VITE_USE_MOCK === "true";
const PAGE = 50;

export const getStaff = async (): Promise<StaffMember[]> =>
  (isMock() ? await mock.getStaff() : (await apiGet<{ staff: WireStaff[] }>("/v1/staff")).staff).map(staffFromWire);

export const createStaff = async (input: NewStaff, password: string, key: string): Promise<SetupCode> => {
  const body = toWireNewStaff(input, password);
  return setupCodeFromWire(isMock() ? await mock.createStaff(body) : await apiPost<WireSetupCode>("/v1/staff", body, key));
};
export const setAccess = async (id: number, change: AccessChange, password: string, key: string): Promise<StaffMember> => {
  const body = toWireAccess(change, password);
  return staffFromWire(isMock() ? await mock.setAccess(id, body) : await apiPost<WireStaff>(`/v1/staff/${id}/access`, body, key));
};
export const resetPassword = async (id: number, reason: string, password: string, key: string): Promise<SetupCode> => {
  const body = { reason: reason.trim(), current_password: password };
  return setupCodeFromWire(isMock() ? await mock.resetPassword(id, body) : await apiPost<WireSetupCode>(`/v1/staff/${id}/password-reset`, body, key));
};
export const setPassword = (email: string, code: string, password: string): Promise<void> =>
  isMock() ? mock.setPassword() : apiPost<void>("/v1/auth/password", { email: email.trim(), setup_code: code.trim(), password });

export const getAudit = async (filter: AuditFilter, cursor: string | null): Promise<AuditPage> => {
  const query = auditQuery(filter, cursor, PAGE);
  return auditFromWire(isMock() ? await mock.getAudit(new URLSearchParams(query)) : await apiGet<WireAuditPage>(`/v1/audit?${query}`));
};
