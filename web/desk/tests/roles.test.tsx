// What each role sees in RatelDesk (ADR 0014): the menu, the pages behind it, and the buttons that change things. The
// API checks every call again; these tests make sure nobody is shown a page or button the API would refuse.
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "../src/components/layout/AppShell";
import { Home, RequirePermission } from "../src/components/layout/RequirePermission";
import LineDetailScreen from "../src/screens/line-detail/LineDetailScreen";
import LinesScreen from "../src/screens/lines/LinesScreen";
import StockScreen from "../src/screens/stock/StockScreen";
import type { AuthUser } from "../src/lib/authContext";
import { HIDDEN_CUSTOMER } from "../src/lib/messages";
import { asStaff } from "./staff";

const menuFor = (role: AuthUser["role"], permissions?: string[]) => {
  render(asStaff(role, <MemoryRouter><Routes><Route element={<AppShell />}><Route index element={<p>home</p>} /></Route></Routes></MemoryRouter>, permissions));
  return screen.getAllByRole("link").map((l) => l.textContent).filter(Boolean);
};

describe("the menu", () => {
  it("shows network operations lines, plans and the network only", () => {
    expect(menuFor("Network Operations")).toEqual(["Lines", "Plans & Bundles", "Network", "Call records"]);
  });

  it("shows the network to admins but not to customer care or auditors", () => {
    expect(menuFor("Super Admin")).toContain("Network");
    cleanup();
    expect(menuFor("Customer Care")).not.toContain("Network");
    cleanup();
    expect(menuFor("Auditor")).not.toContain("Network");
  });

  it("shows an auditor every record but no Sell SIM", () => {
    const menu = menuFor("Auditor");
    expect(menu).not.toContain("Sell SIM");
    expect(menu).toEqual(expect.arrayContaining(["Dashboard", "Lines", "Customers", "Plans & Bundles", "Airtime & ledger"]));
  });

  it("shows Call records to those who may read everyone's calls: not customer care (ADR 0023)", () => {
    for (const [role, shown] of [["Super Admin", true], ["Auditor", true], ["Network Operations", true], ["Customer Care", false]] as const) {
      expect(menuFor(role).includes("Call records"), role).toBe(shown);
      cleanup();
    }
  });

  it("shows Staff & Audit to admins and auditors only", () => {
    for (const [role, shown] of [["Super Admin", true], ["Auditor", true], ["Customer Care", false], ["Network Operations", false]] as const) {
      expect(menuFor(role).includes("Staff & Audit"), role).toBe(shown);
      cleanup();
    }
  });

  it("follows the list the API sent, not the role's name", () => {
    expect(menuFor("Super Admin", ["read_lines"])).toEqual(["Lines"]);
  });

  it("shows a role this build does not know nothing, not even the search", () => {
    render(asStaff("Staff", <MemoryRouter><Routes><Route element={<AppShell />}><Route index element={<p>home</p>} /></Route></Routes></MemoryRouter>));
    expect(screen.queryAllByRole("link").map((l) => l.textContent).filter(Boolean)).toEqual([]);
    expect(screen.queryByLabelText("Search lines")).not.toBeInTheDocument();
  });
});

describe("pages", () => {
  const at = (role: AuthUser["role"], path: string) =>
    render(asStaff(role,
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route index element={<Home dashboard={<p>dashboard</p>} />} />
          <Route path="customers" element={<RequirePermission needs="read_customers" title="Customers"><p>customer list</p></RequirePermission>} />
          <Route path="lines" element={<p>lines page</p>} />
          <Route path="network" element={<p>network page</p>} />
        </Routes>
      </MemoryRouter>));

  it("start network operations on the Network page instead of the money dashboard", () => {
    at("Network Operations", "/");
    expect(screen.getByText("network page")).toBeInTheDocument();
  });

  it("start everyone who sees money on the dashboard", () => {
    at("Auditor", "/");
    expect(screen.getByText("dashboard")).toBeInTheDocument();
  });

  it("answer a typed-in address the role may not see with a note, not the page", () => {
    at("Network Operations", "/customers");
    expect(screen.queryByText("customer list")).not.toBeInTheDocument();
    expect(screen.getByText(/your role does not include this page/i)).toBeInTheDocument();
  });
});

describe("customers' details", () => {
  const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const linePage = (role: AuthUser["role"], path: string) => render(asStaff(role,
    <QueryClientProvider client={client()}>
      <MemoryRouter initialEntries={[path]}><Routes><Route path="/lines/:lineId" element={<LineDetailScreen />} /></Routes></MemoryRouter>
    </QueryClientProvider>));
  const lineList = (role: AuthUser["role"]) => render(asStaff(role,
    <QueryClientProvider client={client()}><MemoryRouter><LinesScreen /></MemoryRouter></QueryClientProvider>));

  it("are not in the lines list for network operations", async () => {
    lineList("Network Operations");
    expect(await screen.findByRole("columnheader", { name: "Number" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Customer" })).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText("Phone number, ICCID or IMSI")).toBeInTheDocument();
    cleanup();
    lineList("Customer Care");
    expect(await screen.findByRole("columnheader", { name: "Customer" })).toBeInTheDocument();
  });

  it("keeps the receipts tab and its deep link behind the finance permission", async () => {
    linePage("Network Operations", "/lines/100?tab=receipts");
    expect(await screen.findByRole("tab", { name: /overview/i })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("tab", { name: /recharges/i })).not.toBeInTheDocument();
    cleanup();
    linePage("Customer Care", "/lines/100?tab=receipts");
    expect(await screen.findByRole("tab", { name: "Recharges & bundles" }, { timeout: 5000 })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByText("No recharges or bundles yet.")).toBeInTheDocument();
  });

  it("leave network operations without the name or the calls, even at a typed-in address", async () => {
    linePage("Network Operations", "/lines/100?tab=calls");
    expect(await screen.findByRole("tab", { name: /overview/i }, { timeout: 5000 })).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("tab", { name: /calls/i })).not.toBeInTheDocument();
    expect(screen.getByText(HIDDEN_CUSTOMER)).toBeInTheDocument();
    cleanup();
    linePage("Customer Care", "/lines/100");
    expect(await screen.findByRole("tab", { name: /calls/i }, { timeout: 5000 })).toBeInTheDocument();
  });
});

describe("buttons that change things", () => {
  const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

  it("are not on a line for an auditor or network operations", async () => {
    for (const role of ["Auditor", "Network Operations"] as const) {
      const { unmount } = render(asStaff(role,
        <QueryClientProvider client={client()}>
          <MemoryRouter initialEntries={["/lines/100"]}><Routes><Route path="/lines/:lineId" element={<LineDetailScreen />} /></Routes></MemoryRouter>
        </QueryClientProvider>));
      expect(await screen.findByRole("tab", { name: /overview/i }, { timeout: 5000 })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /renew or change plan|buy bundle/i })).not.toBeInTheDocument();
      const more = screen.queryByRole("button", { name: /^more actions for/i }); // an auditor's holds the wallet link only
      if (more) { await userEvent.setup().click(more); expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["View airtime and ledger"]); }
      unmount();
    }
  });

  it("are on a line for customer care, except terminating it", async () => {
    render(asStaff("Customer Care",
      <QueryClientProvider client={client()}>
        <MemoryRouter initialEntries={["/lines/100"]}><Routes><Route path="/lines/:lineId" element={<LineDetailScreen />} /></Routes></MemoryRouter>
      </QueryClientProvider>));
    expect(await screen.findByRole("button", { name: /^renew or change plan$/i }, { timeout: 5000 })).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: /^more actions for/i }));
    expect(screen.getByRole("menuitem", { name: /suspend line/i })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /terminate line/i })).not.toBeInTheDocument();
  });

  it("are not on voucher batches for customer care, who still sees them", async () => {
    render(asStaff("Customer Care",
      <QueryClientProvider client={client()}>
        <MemoryRouter initialEntries={["/inventory?tab=vouchers"]}><StockScreen /></MemoryRouter>
      </QueryClientProvider>));
    expect(await screen.findByText("Voucher batches")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request voucher batch" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Lock/ })).not.toBeInTheDocument();
  });
});
