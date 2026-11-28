import { Navigate } from "react-router";
import type { ReactElement } from "react";
import { screenOffered } from "../../lib/features";
import { useCan, type Permission } from "../../lib/permissions";
import PlaceholderScreen from "../../screens/PlaceholderScreen";
import { NAV } from "./nav";

// A screen for someone whose role may not see it answers with a plain note, also when its address is typed in. The API
// refuses the data anyway (403); this only avoids a page full of errors.
export function RequirePermission({ needs, title, children }: { needs: Permission; title: string; children: ReactElement }) {
  const can = useCan();
  if (can(needs)) return children;
  return <PlaceholderScreen title={title} reason="Your role does not include this page. Ask an admin if your work needs it." />;
}

// The home page is the dashboard (money). Someone whose role does not see money starts on the Network page when they may
// see it (network operations), otherwise on the first page they may see.
export function Home({ dashboard }: { dashboard: ReactElement }) {
  const can = useCan();
  if (can("read_finance")) return dashboard;
  const first = can("view_network") ? NAV.find((n) => n.to === "/network") : NAV.find((n) => n.to !== "/" && can(n.needs) && screenOffered(n.to));
  return first ? <Navigate to={first.to} replace /> : <PlaceholderScreen title="Welcome" reason="Your role does not include any page yet. Ask an admin." />;
}
