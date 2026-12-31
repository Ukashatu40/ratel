import type { IconName } from "../ui";
import type { Permission } from "../../lib/permissions";

// The main menu, grouped by the work each page belongs to. An entry shows only to someone whose role holds `needs`
// (ADR 0014), and only when the screen is in the API (lib/features.ts). The same `needs` guards the address, so typing
// it in does not get round the menu. A group with no entry to show is not shown.
export const NAV_GROUPS = ["Daily work", "Catalogue and stock", "Money", "Administration"] as const;
export type NavGroup = (typeof NAV_GROUPS)[number];

export const NAV: { to: string; label: string; icon: IconName; needs: Permission; group: NavGroup }[] = [
  { to: "/", label: "Dashboard", icon: "dashboard", needs: "read_finance", group: "Daily work" },
  { to: "/sales/activate", label: "Sell SIM", icon: "sim", needs: "create_line", group: "Daily work" },
  { to: "/lines", label: "Lines", icon: "lines", needs: "read_lines", group: "Daily work" },
  { to: "/customers", label: "Customers", icon: "customers", needs: "read_customers", group: "Daily work" },
  { to: "/plans", label: "Plans & Bundles", icon: "plans", needs: "read_catalogue", group: "Catalogue and stock" },
  { to: "/inventory", label: "Stock & Vouchers", icon: "stock", needs: "read_stock", group: "Catalogue and stock" },
  { to: "/finance/wallet", label: "Airtime & ledger", icon: "wallet", needs: "read_finance", group: "Money" },
  { to: "/finance/reports", label: "Reports", icon: "reports", needs: "read_finance", group: "Money" },
  { to: "/admin/audit", label: "Staff & Audit", icon: "staff", needs: "read_staff", group: "Administration" },
  { to: "/network", label: "Network", icon: "network", needs: "view_network", group: "Administration" },
  { to: "/calls", label: "Call records", icon: "calls", needs: "read_calls", group: "Administration" },
];
