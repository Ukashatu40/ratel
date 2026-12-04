import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, it, expect, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthContext, type AuthUser } from "../src/lib/authContext";
import LineDetailScreen from "../src/screens/line-detail/LineDetailScreen";
import { OverviewTab } from "../src/screens/line-detail/OverviewTab";
import * as api from "../src/screens/line-detail/api";
import type { LineDetail, NetworkCheck } from "../src/screens/line-detail/types";
import { ApiError } from "../src/lib/api";

// Mock lines are numbered from 100. 100 is active, 128 awaits activation. Each care test uses its own line.
const ACTIVE = "100";
const AWAITING = "128";

function renderLineDetail(lineId = ACTIVE, role: AuthUser["role"] = "Super Admin") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const auth = { user: { name: "Test Staff", email: "staff@example.test", role }, ready: true, signIn: async () => {}, signOut: async () => {} };
  return render(
    <AuthContext.Provider value={auth}>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[`/lines/${lineId}`]}>
          <Routes>
            <Route path="/lines/:lineId" element={<LineDetailScreen />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </AuthContext.Provider>,
  );
}

const findButton = (name: RegExp) => screen.findByRole("button", { name }, { timeout: 5000 });

describe("Line detail page (mock mode)", () => {
  it("shows the four tabs and the attach notice", async () => {
    renderLineDetail();
    expect(await screen.findByText(/Changes take effect when the phone next attaches/i, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /overview/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /usage/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /calls/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /history/i })).toBeInTheDocument();
  });

  it("switches to the Usage tab and shows intervals", async () => {
    const user = userEvent.setup();
    renderLineDetail();
    await user.click(await screen.findByRole("tab", { name: /usage/i }, { timeout: 5000 }));
    expect(await screen.findByText(/Usage: 5-minute intervals/i, {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("switches to the Calls tab and shows how each call ended, without a bearer column", async () => {
    const user = userEvent.setup();
    renderLineDetail();
    await user.click(await screen.findByRole("tab", { name: /calls/i }, { timeout: 5000 }));
    expect((await screen.findAllByText("Answered", {}, { timeout: 5000 })).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/could not be reached/i).length).toBeGreaterThan(0);
    expect(screen.queryByText(/QCI/i)).not.toBeInTheDocument();
    expect(screen.getByText(/from the last 30 days/i)).toBeInTheDocument();
  }, 15000);

  it("is still reachable by IMSI for the screens that link that way", async () => {
    renderLineDetail("621000000000100");
    expect(await screen.findByRole("heading", { name: /234 700 000 0100/ }, { timeout: 5000 })).toBeInTheDocument();
  });

  it("suspends a line with a reason, then reinstates it", async () => {
    const user = userEvent.setup();
    renderLineDetail("101");
    await user.click(await findButton(/^suspend line$/i));
    expect(await screen.findByRole("heading", { name: /suspend .*\?/i })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/^reason$/i), "lost_sim");
    await user.type(screen.getByLabelText(/additional note/i), "phone stolen");
    await user.click(screen.getAllByRole("button", { name: /^suspend line$/i }).at(-1)!);

    // It is suspended now: reinstating is offered, suspending is not.
    await user.click(await findButton(/^reinstate line$/i));
    expect(screen.queryByRole("button", { name: /^suspend line$/i })).not.toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: /^reinstate line$/i }).at(-1)!);
    expect(await findButton(/^suspend line$/i)).toBeEnabled();
  });

  it("lets only an admin terminate, and terminating is final", async () => {
    const user = userEvent.setup();
    const { unmount } = renderLineDetail("102", "Customer Care");
    await findButton(/^suspend line$/i);
    expect(screen.queryByRole("button", { name: /terminate line/i })).not.toBeInTheDocument();
    unmount();

    renderLineDetail("102", "Super Admin");
    await user.click(await findButton(/^terminate line$/i));
    expect(await screen.findByText(/this is final/i)).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: /^terminate line$/i }).at(-1)!);
    await waitFor(() => expect(screen.queryByRole("button", { name: /^terminate line$/i })).not.toBeInTheDocument(), { timeout: 5000 });
    expect(screen.getByRole("button", { name: /^suspend line$/i })).toBeDisabled();
  });

  it("picks up a sale that stopped before activation", async () => {
    const user = userEvent.setup();
    renderLineDetail(AWAITING);
    expect(await screen.findByRole("heading", { name: /collect payment and activate/i }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^buy plan$/i })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /simulate a card top-up/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^buy plan$/i })).toBeEnabled(), { timeout: 5000 });
    await user.click(screen.getByRole("button", { name: /^buy plan$/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^activate line$/i })).toBeEnabled(), { timeout: 5000 });
    await user.click(screen.getByRole("button", { name: /^activate line$/i }));
    expect(await screen.findByRole("heading", { name: /line activated/i }, { timeout: 5000 })).toBeInTheDocument();
  });
});

describe("Overview: the allowance from RatelBSS and the network check from RatelLink", () => {
  const PLAN_END = 1795000000;
  const base: LineDetail = {
    lineId: 7, planId: "1", imsi: "621000000000150", iccid: "8923400000000000150", msisdn: "2347000000150", state: "active",
    customerId: "1", customerName: "Demo Customer Three", planName: "Lab weekly",
    planEndsEpoch: PLAN_END, allowanceEndedEpoch: null, allowanceTotalBytes: 2e9, allowanceUsedBytes: 5e8,
    buckets: [{ bucketId: 1, kind: "plan", name: "Lab weekly", totalBytes: 2e9, usedBytes: 5e8, validFrom: PLAN_END - 7 * 86400, validTo: PLAN_END }],
    speedUlMbps: 10, speedDlMbps: 20, dailyUsage: [{ date: "2026-11-23", bytes: 30000000 }],
  };
  const inService: NetworkCheck = {
    status: "active", ueIp: "10.45.0.2", apns: ["ratelplus.net", "ims"], speedUlMbps: 10, speedDlMbps: 20, matches: true, differences: [], checkedAt: 1794700000,
  };

  function renderOverview(line: LineDetail, network: () => Promise<NetworkCheck>) {
    vi.spyOn(api, "getNetwork").mockImplementation(network);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(<QueryClientProvider client={queryClient}><OverviewTab line={line} lineKey="7" /></QueryClientProvider>);
  }
  afterEach(() => vi.restoreAllMocks());

  it("shows what is used of the buckets valid now and until when", async () => {
    renderOverview(base, async () => inService);
    expect(screen.getByRole("img", { name: /25% used/ })).toBeInTheDocument();
    expect(screen.getByText("500.0 MB of 2.0 GB used")).toBeInTheDocument();
    expect(screen.getByText(/^Valid until /)).toBeInTheDocument();
    expect(await screen.findByText("Matches RatelLink")).toBeInTheDocument();
    expect(screen.getByText("10.45.0.2")).toBeInTheDocument();
    expect(screen.getByText("In service")).toBeInTheDocument();
    expect(screen.getByText("On, 10 up / 20 down Mbps")).toBeInTheDocument();
  });

  it("shows a small plan in MB, not as 0.0 GB", () => {
    renderOverview({ ...base, allowanceTotalBytes: 5e6, allowanceUsedBytes: 5e6, buckets: [] }, async () => inService);
    expect(screen.getByText("5.0 MB of 5.0 MB used")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /100% used/ })).toBeInTheDocument();
  });

  it("lists the buckets when there is more than one", () => {
    const bundle = { bucketId: 2, kind: "bundle" as const, name: null, totalBytes: 1e9, usedBytes: 0, validFrom: PLAN_END - 86400, validTo: PLAN_END + 86400 };
    renderOverview({ ...base, buckets: [...base.buckets, bundle] }, async () => inService);
    expect(screen.getByLabelText("Allowance buckets")).toHaveTextContent(/Lab weekly: 1\.5 GB left.*Bundle: 1\.0 GB left/);
  });

  it("says when an expired line's data ended and that calls and texts still work", async () => {
    const expired = { ...base, state: "expired" as const, planEndsEpoch: null, allowanceEndedEpoch: PLAN_END, allowanceTotalBytes: 0, allowanceUsedBytes: 0, buckets: [] };
    renderOverview(expired, async () => ({ ...inService, apns: ["ims"] }));
    expect(screen.getByText("No data allowance")).toBeInTheDocument();
    expect(screen.getByText(/^Ended /)).toBeInTheDocument();
    expect(screen.getByText(/stays on the network without internet: calls and texts still work/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /no allowance/ }).querySelectorAll("circle")).toHaveLength(1); // no dot for an empty ring
    expect(await screen.findByText("Off")).toBeInTheDocument();
  });

  it("counts the data APN under its old name too while the rename runs", async () => {
    renderOverview(base, async () => ({ ...inService, apns: ["internet", "ims"] }));
    expect(await screen.findByText("On, 10 up / 20 down Mbps")).toBeInTheDocument();
  });

  it("keeps \"Not started\" for a line that is not activated yet", () => {
    renderOverview({ ...base, state: "awaiting_activation", planEndsEpoch: null, allowanceTotalBytes: 0, allowanceUsedBytes: 0, buckets: [] }, async () => inService);
    expect(screen.getByText("Not started")).toBeInTheDocument();
  });

  it("lists what does not match RatelLink", async () => {
    renderOverview(base, async () => ({ ...inService, apns: ["ims"], matches: false, differences: ["internet_off"] }));
    expect(await screen.findByText("Does not match")).toBeInTheDocument();
    expect(screen.getByLabelText("Differences from RatelLink")).toHaveTextContent(/internet is off/);
  });

  it("says the check was not made when RatelLink does not answer, and offers to try again", async () => {
    const user = userEvent.setup();
    const network = vi.fn().mockRejectedValueOnce(new ApiError(503, "unavailable", "RatelLink did not answer.")).mockResolvedValueOnce(inService);
    renderOverview(base, network);
    expect(await screen.findByText(/Not checked: RatelLink did not answer/)).toBeInTheDocument();
    expect(screen.getByText("500.0 MB of 2.0 GB used")).toBeInTheDocument(); // the rest of the page still works
    await user.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText("Matches RatelLink")).toBeInTheDocument();
  });
});
