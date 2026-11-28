// Tests render screens as a signed-in staff member of a given role (ADR 0014). Without a list of permissions the role's
// usual one applies (src/lib/permissions.ts), as in mock mode.
import type { ReactElement } from "react";
import { AuthContext, type AuthUser } from "../src/lib/authContext";

export const asStaff = (role: AuthUser["role"], ui: ReactElement, permissions?: string[]) => (
  <AuthContext.Provider value={{ user: { name: "Test Staff", email: "staff@example.test", role, permissions }, ready: true, signIn: async () => {}, signOut: async () => {} }}>
    {ui}
  </AuthContext.Provider>
);
