import type { IconName } from "../ui";
import type { Permission } from "../../lib/permissions";

// The main menu. An entry shows only to someone whose role holds `needs` (ADR 0014), and only when the screen is in the
// API (lib/features.ts). The same `needs` guards the address, so typing it in does not get round the menu.
export const NAV: { to: string; label: string; icon: IconName; needs: Permission }[] = [
  { to: "/", label: "Dashboard", icon: "dashboard", needs: "read_finance" },
  { to: "/sales/activate", label: "Sell SIM", icon: "sim", needs: "create_line" },
  { to: "/lines", label: "Lines", icon: "lines", needs: "read_lines" },
  { to: "/customers", label: "Customers", icon: "customers", needs: "read_customers" },
  { to: "/plans", label: "Plans & Bundles", icon: "plans", needs: "read_catalogue" },
  { to: "/inventory", label: "Stock & Vouchers", icon: "stock", needs: "read_stock" },
  { to: "/finance/wallet", label: "Wallet", icon: "wallet", needs: "read_finance" },
  { to: "/finance/reports", label: "Reports", icon: "reports", needs: "read_finance" },
  { to: "/admin/audit", label: "Staff & Audit", icon: "staff", needs: "read_finance" },
  { to: "/network", label: "Network", icon: "network", needs: "view_network" },
];
