import { createContext, useContext } from "react";

// The role names shown in the UI. The API uses "agent" / "admin" / "noc" / "auditor" (ADR 0014); "Staff" stands for a
// role this build does not know. `permissions` is what GET /v1/auth/me sent (lib/permissions.ts); without it (mock mode,
// tests) the role's usual list applies.
export type RoleLabel = "Customer Care" | "Super Admin" | "Network Operations" | "Auditor" | "Staff";
export interface AuthUser { name: string; email: string; role: RoleLabel; permissions?: readonly string[] }
export interface AuthValue {
  user: AuthUser | null;
  ready: boolean; // false until we know whether a session exists (the page just loaded)
  signIn: (email: string, password: string) => Promise<void>; // throws ApiError when refused
  signOut: () => Promise<void>;
}

export const AuthContext = createContext<AuthValue | null>(null);

export function useAuth(): AuthValue {
  const v = useContext(AuthContext);
  if (!v) throw new Error("useAuth must be used inside <AuthProvider>");
  return v;
}