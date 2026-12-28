import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, it, expect, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthContext, type AuthUser } from "../src/lib/authContext";
import LineDetailScreen from "../src/screens/line-detail/LineDetailScreen";
import { OverviewTab } from "../src/screens/line-detail/OverviewTab";
import * as api from "../src/screens/line-detail/api";
import { mockSims, mockWelcomePlan } from "../src/screens/sell-sim/mock";
import * as sales from "../src/screens/sell-sim/api";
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
const more = () => findButton(/^more actions for/i);
afterEach(() => vi.restoreAllMocks());

describe("Line detail page (mock mode)", () => {
  it("shows the five tabs and the attach notice", async () => {
    renderLineDetail();
    expect(await screen.findByText(/Changes take effect when the phone next attaches/i, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /overview/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /usage/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /calls/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /recharges & bundles/i })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /history/i })).toBeInTheDocument();
  });

  it("switches to the Usage tab and shows intervals", async () => {
    const user = userEvent.setup();
    renderLineDetail();
    await user.click(await screen.findByRole("tab", { name: /usage/i }, { timeout: 5000 }));
    expect(await screen.findByRole("heading", { name: /usage, in 5-minute intervals/i }, { timeout: 5000 })).toBeInTheDocument();
    expect(await screen.findByText(/from the last 24 hours/i, {}, { timeout: 5000 })).toBeInTheDocument();
  }, 15000);

  it("switches to the Calls tab and shows how each call ended, without a bearer column", async () => {
    const user = userEvent.setup();
    renderLineDetail();
    await user.click(await screen.findByRole("tab", { name: /calls/i }, { timeout: 5000 }));
    expect((await screen.findAllByText("Answered", {}, { timeout: 5000 })).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/could not be reached/i).length).toBeGreaterThan(0);
    expect(screen.queryByText(/QCI/i)).not.toBeInTheDocument();
    expect(screen.getByText(/from the last 30 days/i)).toBeInTheDocument();
  }, 15000);

  it("shows the device and lets a seller switch it to a desk phone and back", async () => {
    renderLineDetail("103");
    const row = (await screen.findByText("Device", {}, { timeout: 5000 })).parentElement!;
    expect(within(row).getByText("Phone")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Change" }));
    expect(screen.getByText(/a phone on this line gets no internet/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Make it a desk phone with WiFi" }));
    expect(await screen.findByText("Desk phone with WiFi", {}, { timeout: 5000 })).toBeInTheDocument();
    await userEvent.click(within(screen.getByText("Device").parentElement!).getByRole("button", { name: "Change" }));
    await userEvent.click(screen.getByRole("button", { name: "Make it a phone" }));
    await waitFor(() => expect(within(screen.getByText("Device").parentElement!).getByText("Phone")).toBeInTheDocument(), { timeout: 5000 });
  });

  it("does not offer the device switch to a role that cannot sell", async () => {
    renderLineDetail("104", "Network Operations");
    const row = (await screen.findByText("Device", {}, { timeout: 5000 })).parentElement!;
    expect(within(row).queryByRole("button", { name: "Change" })).toBeNull();
  });

  it("is still reachable by IMSI for the screens that link that way", async () => {
    renderLineDetail("621000000000100");
    expect(await screen.findByRole("heading", { name: /234 700 000 0100/ }, { timeout: 5000 })).toBeInTheDocument();
  });

  it("suspends a line with a reason, then reinstates it", async () => {
    const user = userEvent.setup();
    renderLineDetail("101");
    await user.click(await more());
    await user.click(screen.getByRole("menuitem", { name: /^suspend line$/i }));
    expect(await screen.findByRole("heading", { name: /suspend .*\?/i })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/^reason$/i), "lost_sim");
    await user.type(screen.getByLabelText(/additional note/i), "phone stolen");
    await user.click(screen.getByRole("button", { name: /^suspend line$/i }));

    // It is suspended now: reinstating is offered, suspending is not, and nothing can be bought.
    expect(await screen.findByText("Suspended", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^renew or change plan$/i })).not.toBeInTheDocument();
    await user.click(await more());
    expect(screen.queryByRole("menuitem", { name: /^suspend line$/i })).not.toBeInTheDocument();
    await user.click(screen.getByRole("menuitem", { name: /^reinstate line$/i }));
    await user.click(screen.getByRole("button", { name: /^reinstate line$/i }));
    expect(await screen.findAllByText("Active", {}, { timeout: 5000 })).toHaveLength(2);
    await user.click(await more());
    expect(screen.getByRole("menuitem", { name: /^suspend line$/i })).toBeEnabled();
  });

  it("lets only an admin terminate, and terminating is final", async () => {
    const user = userEvent.setup();
    const { unmount } = renderLineDetail("102", "Customer Care");
    await user.click(await more());
    expect(screen.getByRole("menuitem", { name: /^suspend line$/i })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /terminate line/i })).not.toBeInTheDocument();
    unmount();

    renderLineDetail("102", "Super Admin");
    await user.click(await more());
    await user.click(screen.getByRole("menuitem", { name: /^terminate line$/i }));
    expect(await screen.findByText(/this is final/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^terminate line$/i }));
    expect(await screen.findByText("Terminated", {}, { timeout: 5000 })).toBeInTheDocument();
    await user.click(await more());
    expect(screen.queryByRole("menuitem", { name: /^terminate line$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /^suspend line$/i })).not.toBeInTheDocument(); // nothing changes a terminated line
  });

  it("renews the plan from the wallet, and only once the wallet covers it", async () => {
    const user = userEvent.setup();
    renderLineDetail("103");
    await user.click(await findButton(/^renew or change plan$/i));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/the airtime balance is short by/i, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /^renew plan$/i })).toBeDisabled();
    await user.click(within(dialog).getByRole("button", { name: /simulate a card top-up/i }));
    await waitFor(() => expect(within(dialog).getByRole("button", { name: /^renew plan$/i })).toBeEnabled(), { timeout: 5000 });
    expect(within(dialog).getByText("Balance after")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: /^renew plan$/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), { timeout: 5000 });
  });

  it("says so, and keeps the dialog open, when the purchase is refused", async () => {
    const user = userEvent.setup();
    vi.spyOn(sales, "getWallet").mockResolvedValue({ balanceKobo: 10_000_000, ledgerSumKobo: 10_000_000 });
    vi.spyOn(sales, "buyOffer").mockRejectedValue(new ApiError(409, "conflict", "This plan is no longer on sale"));
    renderLineDetail("104");
    await user.click(await findButton(/^renew or change plan$/i));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(within(dialog).getByRole("button", { name: /^renew plan$/i })).toBeEnabled(), { timeout: 5000 });
    await user.click(within(dialog).getByRole("button", { name: /^renew plan$/i }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/nothing was bought: this plan is no longer on sale/i);
  });

  // The first plan in the dialog that is not the line's own.
  const anotherPlan = (dialog: HTMLElement) => within(dialog).getAllByRole<HTMLInputElement>("radio").find((r) => !r.checked)!;

  it("moves the line to another plan, then buys that plan", async () => {
    const user = userEvent.setup();
    vi.spyOn(sales, "getWallet").mockResolvedValue({ balanceKobo: 10_000_000, ledgerSumKobo: 10_000_000 });
    const move = vi.spyOn(api, "changePlan").mockResolvedValue();
    const buy = vi.spyOn(sales, "buyOffer").mockResolvedValue({ priceKobo: 1, netKobo: 1, vatKobo: 0, balanceKobo: 1, validTo: null, replayed: false });
    renderLineDetail("104");
    await user.click(await findButton(/^renew or change plan$/i));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/\(current plan\)/i, {}, { timeout: 5000 })).toBeInTheDocument();
    // Nothing chosen yet: the line's own plan is the one on offer, as before.
    expect(within(dialog).getByRole("button", { name: /^renew plan$/i })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /^change plan only$/i })).not.toBeInTheDocument();

    const other = anotherPlan(dialog);
    await user.click(other);
    expect(within(dialog).getByText(/its new speed reaches the phone the next time it attaches/i)).toBeInTheDocument();
    await user.click(await within(dialog).findByRole("button", { name: /^change plan and buy$/i }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), { timeout: 5000 });
    expect(move).toHaveBeenCalledTimes(1);
    expect(move.mock.calls[0].slice(0, 2)).toEqual(["104", other.value]);
    expect(buy).toHaveBeenCalledTimes(1);
    expect(buy.mock.calls[0][1]).toMatchObject({ kind: "plan", id: other.value });
    // The move is asked for first: a purchase of a plan the line is not on would leave it on the old one.
    expect(move.mock.invocationCallOrder[0]).toBeLessThan(buy.mock.invocationCallOrder[0]);
  });

  it("changes the plan only, and buys nothing, when the wallet does not cover the new plan", async () => {
    const user = userEvent.setup();
    vi.spyOn(sales, "getWallet").mockResolvedValue({ balanceKobo: 0, ledgerSumKobo: 0 });
    const move = vi.spyOn(api, "changePlan").mockResolvedValue();
    const buy = vi.spyOn(sales, "buyOffer");
    renderLineDetail("104");
    await user.click(await findButton(/^renew or change plan$/i));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText(/\(current plan\)/i, {}, { timeout: 5000 });
    await user.click(anotherPlan(dialog));
    expect(await within(dialog).findByText(/the airtime balance is short by/i)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /^change plan and buy$/i })).toBeDisabled();
    await user.click(within(dialog).getByRole("button", { name: /^change plan only$/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), { timeout: 5000 });
    expect(move).toHaveBeenCalledTimes(1);
    expect(buy).not.toHaveBeenCalled();
  });

  it("says the line has moved when the purchase after the move is refused", async () => {
    const user = userEvent.setup();
    vi.spyOn(sales, "getWallet").mockResolvedValue({ balanceKobo: 10_000_000, ledgerSumKobo: 10_000_000 });
    vi.spyOn(api, "changePlan").mockResolvedValue();
    vi.spyOn(sales, "buyOffer").mockRejectedValue(new ApiError(402, "payment_required", "The wallet does not cover the price"));
    renderLineDetail("104");
    await user.click(await findButton(/^renew or change plan$/i));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText(/\(current plan\)/i, {}, { timeout: 5000 });
    await user.click(anotherPlan(dialog));
    await user.click(await within(dialog).findByRole("button", { name: /^change plan and buy$/i }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/the line was moved to .+, but nothing was bought: the wallet does not cover the price/i);
  });

  it("keeps the line where it is when the move itself is refused", async () => {
    const user = userEvent.setup();
    vi.spyOn(sales, "getWallet").mockResolvedValue({ balanceKobo: 10_000_000, ledgerSumKobo: 10_000_000 });
    vi.spyOn(api, "changePlan").mockRejectedValue(new ApiError(502, "bad_gateway", "The network service did not accept the change"));
    const buy = vi.spyOn(sales, "buyOffer");
    renderLineDetail("104");
    await user.click(await findButton(/^renew or change plan$/i));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText(/\(current plan\)/i, {}, { timeout: 5000 });
    await user.click(anotherPlan(dialog));
    await user.click(await within(dialog).findByRole("button", { name: /^change plan and buy$/i }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/^nothing was bought: the network service did not accept the change/i);
    expect(buy).not.toHaveBeenCalled();
  });

  it("makes a line on a retired plan choose a plan that is still sold", async () => {
    const user = userEvent.setup();
    vi.spyOn(sales, "getWallet").mockResolvedValue({ balanceKobo: 10_000_000, ledgerSumKobo: 10_000_000 });
    // None of the plans on sale is the line's own: its plan was retired.
    vi.spyOn(sales, "getPlansOnSale").mockResolvedValue([
      { planId: "91", name: "Ratel Classic", priceKobo: 125_000, validityDays: 30, dataBytes: 5_000_000_000, speedUlMbps: 10, speedDlMbps: 20, onExhaustion: "stop", slowUlMbps: 0, slowDlMbps: 0 },
    ]);
    const move = vi.spyOn(api, "changePlan").mockResolvedValue();
    renderLineDetail("104");
    await user.click(await findButton(/^renew or change plan$/i));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/is no longer sold, so it cannot be renewed/i, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(within(dialog).queryByText(/\(current plan\)/i)).not.toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /^renew plan$/i })).toBeDisabled(); // nothing is chosen for it
    await user.click(within(dialog).getByRole("radio", { name: /ratel classic/i }));
    await user.click(within(dialog).getByRole("button", { name: /^change plan only$/i }));
    await waitFor(() => expect(move).toHaveBeenCalledTimes(1));
    expect(move.mock.calls[0].slice(0, 2)).toEqual(["104", "91"]);
  });

  it("offers the bundles on sale and buys the chosen one", async () => {
    const user = userEvent.setup();
    vi.spyOn(sales, "getWallet").mockResolvedValue({ balanceKobo: 10_000_000, ledgerSumKobo: 10_000_000 });
    const buy = vi.spyOn(sales, "buyOffer").mockResolvedValue({ priceKobo: 1, netKobo: 1, vatKobo: 0, balanceKobo: 1, validTo: null, replayed: false });
    renderLineDetail("105");
    await user.click(await findButton(/^buy bundle$/i));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: /^buy bundle$/i })).toBeDisabled(); // nothing chosen yet
    await user.click((await within(dialog).findAllByRole("radio", {}, { timeout: 5000 }))[0]);
    await waitFor(() => expect(within(dialog).getByRole("button", { name: /^buy bundle$/i })).toBeEnabled(), { timeout: 5000 });
    await user.click(within(dialog).getByRole("button", { name: /^buy bundle$/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument(), { timeout: 5000 });
    expect(buy).toHaveBeenCalledTimes(1);
    expect(buy.mock.calls[0][0]).toBe(105);
    expect(buy.mock.calls[0][1].kind).toBe("bundle");
  });

  it("resumes a reserved welcome SIM without a purchase", async () => {
    const user = userEvent.setup();
    const buy = vi.spyOn(sales, "buyPlan");
    const activate = vi.spyOn(sales, "activateWelcome");
    const line = await sales.createLine({
      customerId: "c2", iccid: mockSims[0].iccid, msisdn: "2347000000150", planId: mockWelcomePlan.planId,
    }, "reserved-welcome");
    renderLineDetail(String(line.lineId));
    expect(await screen.findByText("3 GB for 7 days", {}, { timeout: 5000 })).toBeInTheDocument();
    await user.click(await findButton(/^activate sim$/i));
    expect(await findButton(/^renew or change plan$/i)).toBeEnabled();
    expect(activate).toHaveBeenCalledWith(line.lineId);
    expect(buy).not.toHaveBeenCalled();
  }, 10000);

  it("keeps a reservation with the previous profile for review", async () => {
    renderLineDetail("157");
    expect(await screen.findByText(/Registration needs review/i, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^activate sim$/i })).toBeNull();
  });

  it("picks up a sale that stopped before activation", async () => {
    vi.spyOn(sales, "getWelcomePlan").mockResolvedValue(null);
    const user = userEvent.setup();
    renderLineDetail(AWAITING);
    expect(await screen.findByRole("heading", { name: /payment and activation/i }, { timeout: 5000 })).toBeInTheDocument();
    const buy = await findButton(/buy plan for/i);
    expect(buy).toBeDisabled();
    await user.click(await findButton(/simulate a card top-up/i));
    await waitFor(() => expect(buy).toBeEnabled(), { timeout: 5000 });
    await user.click(buy);
    expect(await findButton(/^renew or change plan$/i)).toBeEnabled();
    expect(screen.queryByRole("button", { name: /buy plan for/i })).toBeNull();
  }, 12000);
});

describe("Overview: the allowance from RatelBSS and the network check from RatelLink", () => {
  const PLAN_END = 1795000000;
  const base: LineDetail = {
    lineId: 7, planId: "1", imsi: "621000000000150", iccid: "8923400000000000150", msisdn: "2347000000150", state: "active", routerDevice: false,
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
    // The device switch (router mode) reads the signed-in role, so the tab is rendered signed in.
    const auth = { user: { name: "Test Staff", email: "staff@example.test", role: "Super Admin" as const }, ready: true, signIn: async () => {}, signOut: async () => {} };
    return render(<AuthContext.Provider value={auth}><QueryClientProvider client={queryClient}><OverviewTab line={line} lineKey="7" /></QueryClientProvider></AuthContext.Provider>);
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
    expect(screen.getByText("Provisioned, 10 up / 20 down Mbps")).toBeInTheDocument();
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
    expect(screen.getByText(/SIM stays active for calls, SMS and 555/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /no allowance/ }).querySelectorAll("circle")).toHaveLength(1); // no dot for an empty ring
    expect(await screen.findByText("Off")).toBeInTheDocument();
  });

  it("counts the data APN under its old name too while the rename runs", async () => {
    renderOverview(base, async () => ({ ...inService, apns: ["internet", "ims"] }));
    expect(await screen.findByText("Provisioned, 10 up / 20 down Mbps")).toBeInTheDocument();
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

it("shows a single VAT-inclusive purchase receipt and filters by type", async () => {
  const get = vi.spyOn(api, "getReceipts").mockResolvedValueOnce({ records: [{
    kind: "purchase", channel: "USSD", reference: "RD-32", created_at: 1794700000, amount_kobo: -21500,
    balance_before_kobo: 50000, balance_after_kobo: 28500, vat_kobo: 1500, data_bytes: 1000000000,
    source_kind: "bundle", offer_name: "Daily 1GB", status: "Data expired", valid_from: 1794700000, valid_to: 1794786400,
  }], next_before: null });
  const user = userEvent.setup();
  renderLineDetail(ACTIVE, "Customer Care");
  await user.click(await screen.findByRole("tab", { name: /recharges/i }));
  await user.click(await screen.findByText("Daily 1GB"));
  expect(screen.getByText(/Includes ₦15.00 VAT/)).toBeVisible();
  expect(screen.getByText("Data expired")).toBeVisible();
  expect(screen.getByText("RD-32")).toBeVisible();
  expect(screen.getByText("₦500.00")).toBeVisible();
  await user.click(screen.getByRole("tab", { name: "Auto-renewals" }));
  expect(await screen.findByText("No matching transactions.")).toBeInTheDocument();
  expect(get).toHaveBeenLastCalledWith(ACTIVE, expect.objectContaining({ kind: "renewal" }), null);
});


it("requires customer consent before enabling renewal and lets care turn it off", async () => {
  const user = userEvent.setup();
  renderLineDetail(ACTIVE, "Customer Care");
  await user.click(await findButton(/^turn on auto-renewal$/i));
  expect(screen.getByText("Auto-renewal off")).toBeInTheDocument();
  await user.click(await findButton(/confirm customer consent/i));
  await user.click(await findButton(/^turn off auto-renewal$/i));
  await user.click(await findButton(/confirm turn off/i));
  expect(await screen.findByText("Auto-renewal off")).toBeInTheDocument();
}, 15000);

it("shows renewal to network operations without editing controls", async () => {
  renderLineDetail("104", "Network Operations");
  expect(await screen.findByText("Auto-renewal off", {}, { timeout: 5000 })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /turn on auto-renewal/i })).not.toBeInTheDocument();
});

it("confirms each direction, supports cancel and shows the saved interconnect state", async () => {
  const user = userEvent.setup();
  renderLineDetail();
  const on = await findButton(/^turn on interconnect$/i);
  await user.click(on);
  expect(screen.getByRole("dialog")).toHaveTextContent("carrier costs");
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  await user.click(on);
  await user.click(screen.getByRole("button", { name: /confirm turn on/i }));
  await user.click(await findButton(/^turn off interconnect$/i));
  await user.click(screen.getByRole("button", { name: /confirm turn off/i }));
  expect(await findButton(/^turn on interconnect$/i)).toBeEnabled();
});

it("shows customer care a read-only outgoing interconnect status", async () => {
  renderLineDetail(ACTIVE, "Customer Care");
  expect(await screen.findByRole("region", { name: "Outgoing interconnect" })).toHaveTextContent("Off");
  expect(screen.queryByRole("button", { name: /interconnect/i })).not.toBeInTheDocument();
});


describe("Complimentary data", () => {
  it.each(["Customer Care", "Network Operations", "Auditor"] as const)("hides grants from %s", async role => {
    renderLineDetail(ACTIVE, role);
    await screen.findByRole("tab", { name: "History" }, { timeout: 5000 });
    expect(screen.queryByRole("button", { name: /grant complimentary data/i })).not.toBeInTheDocument();
  });

  it.each(["awaiting_activation", "suspended", "terminated"] as const)("hides grants on %s lines", async state => {
    const line = await api.getLine(ACTIVE);
    vi.spyOn(api, "getLine").mockResolvedValue({ ...line, state });
    renderLineDetail(ACTIVE);
    await screen.findByRole("tab", { name: "History" }, { timeout: 5000 });
    expect(screen.queryByRole("button", { name: /grant complimentary data/i })).not.toBeInTheDocument();
  });

  it("requires review and reason, retries the same grant and leaves the paid path alone", async () => {
    const user = userEvent.setup();
    const buy = vi.spyOn(sales, "buyOffer");
    const grant = vi.spyOn(api, "grantData").mockRejectedValueOnce(new Error("Lost response"));
    renderLineDetail(ACTIVE);
    await user.click(await findButton(/^grant complimentary data$/i));
    const review = await findButton(/^review grant$/i);
    expect(review).toBeDisabled();
    await user.selectOptions(await screen.findByLabelText("Data bundle"), "b1");
    expect(review).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Reason for the grant"), "service_recovery");
    await user.click(review);
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText("1 GB · 7 days")).toBeVisible();
    expect(dialog.getByText("Service recovery")).toBeVisible();
    expect(dialog.getByText(/₦0[.]00/)).toBeVisible();
    expect(grant).not.toHaveBeenCalled();
    await user.click(dialog.getByRole("button", { name: "Confirm grant" }));
    await user.click(await findButton(/^retry same grant$/i));
    expect(await screen.findByText(/no airtime was deducted/i)).toBeInTheDocument();
    expect(grant).toHaveBeenCalledTimes(2);
    expect(grant.mock.calls[1]).toEqual(grant.mock.calls[0]);
    expect(grant.mock.calls[0][1]).toMatchObject({ bundleId: "b1", reason: "service_recovery" });
    expect(buy).not.toHaveBeenCalled();
    await user.click(await findButton(/^done$/i));
    await user.click(screen.getByRole("tab", { name: "History" }));
    expect(await screen.findByText(/Complimentary data · Top-up 1GB · service recovery/i)).toBeInTheDocument();
  });
});
