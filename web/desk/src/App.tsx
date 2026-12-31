import { Link, RouterProvider, createBrowserRouter } from "react-router";
import { AppShell } from "./components/layout/AppShell";
import { RequireAuth } from "./components/layout/RequireAuth";
import { ToastProvider } from "./components/Toast";
import { LoginRoute } from "./components/layout/LoginRoute";
import { RouteError } from "./components/layout/RouteError";
import DashboardScreen from "./screens/dashboard/DashboardScreen";
import CustomersScreen from "./screens/customers/CustomersScreen";
import LineDetailScreen from "./screens/line-detail/LineDetailScreen";
import LinesScreen from "./screens/lines/LinesScreen";
import PlansScreen from "./screens/plans/PlansScreen";
import ReportsScreen from "./screens/reports/ReportsScreen";
import SellSimScreen from "./screens/sell-sim/SellSimScreen";
import SetPasswordScreen from "./screens/SetPasswordScreen";
import StaffScreen from "./screens/staff/StaffScreen";
import StockScreen from "./screens/stock/StockScreen";
import WalletScreen from "./screens/wallet/WalletScreen";
import NetworkScreen from "./screens/network/NetworkScreen";
import CallRecordsScreen from "./screens/call-records/CallRecordsScreen";
import { NOT_YET_IN_API, screenOffered } from "./lib/features";
import type { Permission } from "./lib/permissions";
import { Home, RequirePermission } from "./components/layout/RequirePermission";
import PlaceholderScreen from "./screens/PlaceholderScreen";

// A screen that is not offered against the real API answers with a plain note, also when its address is typed in.
const offered = (path: string, title: string, screen: React.ReactElement) =>
  screenOffered(path) ? screen : <PlaceholderScreen title={title} reason={NOT_YET_IN_API[path]} />;

// A screen for a role without `needs` answers with a note too (ADR 0014; the menu uses the same table, nav.ts).
const scoped = (needs: Permission, title: string, screen: React.ReactElement) => (
  <RequirePermission needs={needs} title={title}>{screen}</RequirePermission>
);

// URL -> screen map. Everything except /login and /set-password sits behind RequireAuth.
const router = createBrowserRouter([
  { path: "/login", element: <LoginRoute />, errorElement: <RouteError bare /> },
  { path: "/set-password", element: <SetPasswordScreen />, errorElement: <RouteError bare /> },
  {
    element: <RequireAuth />,
    errorElement: <RouteError bare />,
    children: [
      {
        element: <AppShell />,
        // A page that fails is replaced by a note inside the shell, so the menu still works.
        children: [{ errorElement: <RouteError />, children: [
          { index: true, element: <Home dashboard={<DashboardScreen />} /> },
          { path: "sales/activate", element: scoped("create_line", "Sell SIM", <SellSimScreen />) },
          { path: "lines", element: scoped("read_lines", "Lines", <LinesScreen />) },
          { path: "lines/:lineId", element: scoped("read_lines", "Line", <LineDetailScreen />) },
          { path: "customers", element: scoped("read_customers", "Customers", <CustomersScreen />) },
          { path: "plans", element: scoped("read_catalogue", "Plans & Bundles", <PlansScreen />) },
          { path: "inventory", element: scoped("read_stock", "Stock & Vouchers", offered("/inventory", "Stock & Vouchers", <StockScreen />)) },
          { path: "finance/wallet", element: scoped("read_finance", "Wallet", <WalletScreen />) },
          { path: "finance/reports", element: scoped("read_finance", "Reports", offered("/finance/reports", "Reports", <ReportsScreen />)) },
          { path: "network", element: scoped("view_network", "Network", <NetworkScreen />) },
          { path: "calls", element: scoped("read_calls", "Call records", <CallRecordsScreen />) },
          { path: "admin/audit", element: scoped("read_staff", "Staff & Audit", <StaffScreen />) },
          { path: "*", element: <PlaceholderScreen title="Page not found" reason="No page has this address. It may have been typed wrongly, or the page may have moved."><p><Link className="btn btn--outline" to="/">Go to the first page</Link></p></PlaceholderScreen> },
        ] }],
      },
    ],
  },
]);

export default function App() {
  return <ToastProvider><RouterProvider router={router} /></ToastProvider>;
}
