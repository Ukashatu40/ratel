import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, it, expect, vi } from "vitest";
import * as sales from "../src/screens/sell-sim/api";
import { mockSims, mockPlans, mockTopUp } from "../src/screens/sell-sim/mock";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { CollectPayment } from "../src/screens/sell-sim/CollectPayment";
import * as wire from "../src/lib/api";
import { firstPlanStatus as readSale, getWelcomePlan, activateWelcome } from "../src/screens/sell-sim/realApi";
import type { CreatedLine } from "../src/screens/sell-sim/types";
import SellSimScreen from "../src/screens/sell-sim/SellSimScreen";

afterEach(() => vi.restoreAllMocks());

function renderSellSim() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <SellSimScreen />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const toSimStep = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.type(await screen.findByRole("searchbox", { name: /search customers/i }), "fatima");
  await user.click(await screen.findByRole("button", { name: /fatima/i }, { timeout: 5000 }));
  await user.click(screen.getByRole("button", { name: /^continue$/i }));
};

describe("SIM and number step (mock mode)", () => {
  it("says why when the SIM's own number cannot be used, and does not go on without a number", async () => {
    vi.spyOn(sales, "getWelcomePlan").mockResolvedValue(null);
    const user = userEvent.setup();
    renderSellSim();
    await toSimStep(user);
    await user.type(await screen.findByLabelText(/last digits on the sim card/i), "0155");
    await user.click(await screen.findByRole("button", { name: new RegExp(mockSims[5].iccid) }, { timeout: 5000 }));
    expect(await screen.findByRole("alert", {}, { timeout: 5000 })).toHaveTextContent(/\+234 700 000 0155, is in use by another line/);
    expect(screen.getByRole("button", { name: /^create line$/i })).toBeDisabled();

    // The exception, said as one: another free number, found by its digits, with a note to write it on the pack.
    await user.click(screen.getByRole("button", { name: /use another number for this sim/i }));
    await user.type(screen.getByLabelText(/digits of another free number/i), "0152");
    await user.click(await screen.findByRole("button", { name: /\+234 700 000 0152/ }, { timeout: 5000 }));
    expect(await screen.findByText(/not the sim's own number/i)).toBeInTheDocument();
    await user.click(await screen.findByRole("radio", { name: /weekly 2gb/i }));
    expect(screen.getByRole("button", { name: /^create line$/i })).toBeEnabled();
  }, 15000); // several server answers in a row

  it("lists the free SIMs before anything is typed, each with its own number, and typing narrows the list", async () => {
    const user = userEvent.setup();
    renderSellSim();
    await toSimStep(user);
    const list = await screen.findByRole("list", { name: "Free SIMs" }, { timeout: 5000 });
    expect(within(list).getAllByRole("button")).toHaveLength(mockSims.length);
    expect(within(list).getByRole("button", { name: new RegExp(mockSims[0].iccid) })).toHaveTextContent("+234 700 000 0150");
    await user.type(screen.getByLabelText(/last digits on the sim card/i), "0152");
    const narrowed = await screen.findByRole("list", { name: "SIMs that match" });
    expect(within(narrowed).getAllByRole("button")).toHaveLength(1);
    await user.clear(screen.getByLabelText(/last digits on the sim card/i));
    expect(within(await screen.findByRole("list", { name: "Free SIMs" })).getAllByRole("button")).toHaveLength(mockSims.length);
  });

  it("shows at most 20 SIMs and searches beyond that list", async () => {
    const many = Array.from({ length: 25 }, (_, i) => ({ ...mockSims[0], iccid: `89234000700000${String(200 + i).padStart(5, "0")}`, imsi: `6210070000${String(200 + i).padStart(5, "0")}` }));
    const late = { ...mockSims[0], iccid: "8923400000000007553", imsi: "621007000037553" };
    const search = vi.spyOn(sales, "getFreeSims").mockImplementation(async (suffix) => suffix === "37553" ? [late] : many.slice(0, 21));
    const user = userEvent.setup();
    renderSellSim();
    await toSimStep(user);
    const list = await screen.findByRole("list", { name: "Free SIMs" }, { timeout: 5000 });
    expect(within(list).getAllByRole("button")).toHaveLength(20);
    expect(screen.getByText(/showing the first 20 free sims/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/last digits on the sim card/i), "37553");
    expect(screen.queryByRole("list", { name: "Free SIMs" })).not.toBeInTheDocument();
    const match = await screen.findByRole("button", { name: new RegExp(late.iccid) });
    expect(search).toHaveBeenCalledWith("37553");
    expect(match).toHaveTextContent("+234 700 003 7553");
  });

  it("says so when no free SIM ends with what was typed", async () => {
    const user = userEvent.setup();
    renderSellSim();
    await toSimStep(user);
    await user.type(await screen.findByLabelText(/last digits on the sim card/i), "9999");
    expect(await screen.findByText(/no free sim ends with 9999/i)).toBeInTheDocument();
  });
});

describe("Sell SIM journey (mock mode)", () => {
  it("blocks a blocked customer from continuing to review", async () => {
    const user = userEvent.setup();
    renderSellSim();

    const search = await screen.findByRole("searchbox", { name: /search customers/i });
    await user.type(search, "danjuma");

    const resultButton = await waitFor(
      () => screen.getByRole("button", { name: /danjuma/i }),
      { timeout: 5000 }
    );
    await user.click(resultButton);

    const continueBtn = screen.getByRole("button", { name: /^continue$/i });
    expect(continueBtn).toBeDisabled();
  });

  it("lets a KYC-verified customer proceed", async () => {
    const user = userEvent.setup();
    renderSellSim();

    const search = await screen.findByRole("searchbox", { name: /search customers/i });
    await user.type(search, "fatima");

    const resultButton = await waitFor(
      () => screen.getByRole("button", { name: /fatima/i }),
      { timeout: 5000 }
    );
    await user.click(resultButton);

    const continueBtn = screen.getByRole("button", { name: /^continue$/i });
    expect(continueBtn).not.toBeDisabled();
  });

  it("supports a legacy paid sale when welcome is disabled", async () => {
    vi.spyOn(sales, "getWelcomePlan").mockResolvedValue(null);
    const user = userEvent.setup();
    renderSellSim();

    await user.type(await screen.findByRole("searchbox", { name: /search customers/i }), "fatima");
    await user.click(await screen.findByRole("button", { name: /fatima/i }, { timeout: 5000 }));
    await user.click(screen.getByRole("button", { name: /^continue$/i }));

    // One field finds the SIM by its last digits; its own number comes with it once the Desk has checked it is free.
    await user.type(await screen.findByLabelText(/last digits on the sim card/i), "0150");
    await user.click(await screen.findByRole("button", { name: new RegExp(mockSims[0].iccid) }, { timeout: 5000 }));
    expect(await screen.findByText("Free", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getAllByText("+234 700 000 0150").length).toBeGreaterThan(0);
    await user.click(await screen.findByRole("radio", { name: /weekly 2gb/i }));
    await user.click(screen.getByRole("button", { name: /^create line$/i }));

    const submit = await screen.findByRole("button", { name: /buy plan for/i }, { timeout: 5000 });
    expect(submit).toBeDisabled();
    await user.click(await screen.findByRole("button", { name: /simulate a card top-up/i }));
    await waitFor(() => expect(submit).toBeEnabled());
    await user.click(submit);
    expect(await screen.findByRole("heading", { name: /line activated/i }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText(/of which VAT/i)).toBeInTheDocument();
  }, 12000);

  it("stops pending KYC before choosing a SIM", async () => {
    const user = userEvent.setup();
    renderSellSim();
    await user.type(await screen.findByRole("searchbox"), "aisha");
    await user.click(await screen.findByRole("button", { name: /aisha sani/i }));
    expect(screen.getByRole("alert")).toHaveTextContent("Do not collect payment");
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    expect(screen.queryByLabelText(/last digits on the sim/i)).toBeNull();
  });
});

const checkout = (line: CreatedLine) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><CollectPayment line={line} customerName="Test" plan={mockPlans[0]} /></MemoryRouter>
  </QueryClientProvider>
);

describe("included registration package", () => {
  it.each([true, false])("registers without payment, activation needs retry=%s", async (fail) => {
    const create = vi.spyOn(sales, "createLine");
    const activate = vi.spyOn(sales, "activateWelcome");
    const wallet = vi.spyOn(sales, "getWallet");
    const buy = vi.spyOn(sales, "buyPlan");
    if (fail) activate.mockRejectedValueOnce(new Error("No network response"));
    const user = userEvent.setup();
    renderSellSim();
    await toSimStep(user);
    await user.click(await screen.findByRole("button", { name: new RegExp(mockSims[3].iccid) }));
    const button = await screen.findByRole("button", { name: "Register and activate" });
    await waitFor(() => expect(button).toBeEnabled());
    expect(screen.getByText("3 GB for 7 days")).toBeInTheDocument();
    expect(screen.getByText("₦500")).toBeInTheDocument();
    expect(screen.queryByText(/wallet|voucher|\bVAT\b|first plan|payment/i)).toBeNull();
    expect(screen.queryByRole("radio", { name: /weekly 2gb/i })).toBeNull();
    await user.click(button);
    if (fail) await user.click(await screen.findByRole("button", { name: "Retry activation" }, { timeout: 3000 }));
    await screen.findByRole("heading", { name: "Line activated" }, { timeout: 4000 });
    expect(screen.getByText("3 GB for 7 days")).toBeInTheDocument();
    expect(create.mock.calls[0][0].planId).toBe("6");
    expect(create).toHaveBeenCalledTimes(1);
    expect(activate).toHaveBeenCalledTimes(fail ? 2 : 1);
    const id = activate.mock.calls[0][0];
    expect(activate).toHaveBeenLastCalledWith(id);
    expect(wallet).not.toHaveBeenCalled();
    expect(buy).not.toHaveBeenCalled();
    expect((await sales.getWallet(id)).balanceKobo).toBe(50000);
  }, 10000);

  it("uses the server profile and never sends money or data amounts", async () => {
    vi.spyOn(wire, "apiGet").mockResolvedValue({
      plans: [{ plan_id: 6, state: "on_sale", validity_days: 7, data_bytes: 3000000000 }],
      welcome: { plan_id: 6, airtime_kobo: 50000 },
    });
    expect((await getWelcomePlan())?.planId).toBe("6");
    const send = vi.spyOn(wire, "apiPost").mockResolvedValue({ line_id: 10, state: "active", plan_id: 6 });
    await activateWelcome(10);
    expect(send).toHaveBeenCalledWith("/v1/lines/10/activate", { welcome: true }, "first-activation-10");
  });

  it.each([[2_000_000_000, 7], [3_000_000_000, 30]])("rejects a different offer (%i bytes, %i days)", async (data_bytes, validity_days) => {
    vi.spyOn(wire, "apiGet").mockResolvedValue({
      plans: [{ plan_id: 6, state: "on_sale", validity_days, data_bytes }],
      welcome: { plan_id: 6, airtime_kobo: 50000 },
    });
    await expect(getWelcomePlan()).rejects.toThrow(/registration package/i);
  });

  it("stops registration if the configured offer cannot be loaded", async () => {
    vi.spyOn(wire, "apiGet").mockResolvedValue({ plans: [], welcome: null });
    await expect(getWelcomePlan()).rejects.toThrow(/registration package/i);
  });
});

describe("first sale recovery", () => {
  it("reopens a paid sale after activation failure without charging the wallet again", async () => {
    const user = userEvent.setup();
    const line = await sales.createLine({ customerId: "c2", iccid: mockSims[1].iccid, msisdn: "2347000000151", planId: "1" }, "test-sale");
    mockTopUp(line.lineId, 2 * mockPlans[0].priceKobo);
    const buy = vi.spyOn(sales, "buyPlan");
    const activate = vi.spyOn(sales, "activateLine").mockRejectedValueOnce(new Error("No reply"));
    const first = checkout(line);
    const submit = await screen.findByRole("button", { name: /buy plan for/i });
    await waitFor(() => expect(submit).toBeEnabled());
    await user.click(submit);
    await screen.findByText(/No reply/i, {}, { timeout: 4000 });
    first.unmount();
    checkout(line);
    const retry = await screen.findByRole("button", { name: /activate paid line/i });
    expect(screen.queryByRole("button", { name: /buy plan/i })).toBeNull();
    await user.click(retry);
    await screen.findByText("Line activated", {}, { timeout: 3000 });
    expect(buy).toHaveBeenCalledTimes(1);
    expect(activate).toHaveBeenCalledTimes(2);
    expect(activate.mock.calls[0]).toEqual(activate.mock.calls[1]);
    expect((await sales.getWallet(line.lineId)).balanceKobo).toBe(mockPlans[0].priceKobo);
  }, 10000);

  it("checks the original sale when the debit succeeded but the response was lost", async () => {
    const user = userEvent.setup();
    const line = await sales.createLine({ customerId: "c2", iccid: mockSims[2].iccid, msisdn: "2347000000152", planId: "1" }, "test-loss");
    mockTopUp(line.lineId, mockPlans[0].priceKobo);
    const original = sales.buyPlan;
    const buy = vi.spyOn(sales, "buyPlan").mockImplementationOnce(async (...args) => {
      await original(...args);
      throw new Error("Lost purchase response");
    });
    checkout(line);
    const submit = await screen.findByRole("button", { name: /buy plan for/i });
    await waitFor(() => expect(submit).toBeEnabled());
    await user.click(submit);
    const retry = await screen.findByRole("button", { name: /activate paid line/i }, { timeout: 4000 });
    await waitFor(() => expect(retry).toBeEnabled());
    await user.click(retry);
    await screen.findByText("Line activated", {}, { timeout: 3000 });
    expect(buy).toHaveBeenCalledTimes(1);
    expect(buy).toHaveBeenCalledWith(line.lineId, "1", `first-plan-${line.lineId}`);
    expect((await sales.getWallet(line.lineId)).balanceKobo).toBe(0);
  }, 10000);

  const line: CreatedLine = { lineId: 10, msisdn: "2347000000150", planId: "1", state: "awaiting_activation", imsi: mockSims[0].imsi, expiresAt: null };
  it("offers no debit when sale status is unavailable", async () => {
    vi.spyOn(sales, "firstPlanStatus").mockRejectedValue(new Error("Unavailable"));
    checkout(line);
    expect(await screen.findByRole("alert")).toHaveTextContent(/needs review/i);
    expect(screen.queryByRole("button", { name: /buy plan|activate paid line/i })).toBeNull();
  });
  it.each([
    [false, "verified", 300, "paid"],
    [true, "verified", 300, "review"],
    [false, "pending", 300, "review"],
    [false, "verified", 0, "review"],
  ] as const)("reads allowance and customer status, blocked=%s KYC=%s remaining=%i", async (blocked, kyc, left, expected) => {
    vi.spyOn(wire, "apiGet").mockResolvedValueOnce({ line_id: 10, customer_id: 1, plan_id: 1, msisdn: line.msisdn, imsi: line.imsi, state: line.state })
      .mockResolvedValueOnce({ customer_id: 1, blocked, kyc_status: kyc })
      .mockResolvedValueOnce({ line_id: 10, last_ended_at: null, buckets: [{ source_kind: "plan", name: mockPlans[0].name }], data_bytes_left: left, valid_to: 1800000000 });
    expect(await readSale(line, mockPlans[0])).toBe(expected);
  });

  it.each([[120000, "unpaid"], [150000, "review"]] as const)("rechecks the current price of an unpaid plan at %i kobo", async (price, expected) => {
    vi.spyOn(wire, "apiGet")
      .mockResolvedValueOnce({ line_id: 10, customer_id: 1, plan_id: 1, msisdn: line.msisdn, imsi: line.imsi, state: line.state })
      .mockResolvedValueOnce({ customer_id: 1, blocked: false, kyc_status: "verified" })
      .mockResolvedValueOnce({ line_id: 10, last_ended_at: null, buckets: [], data_bytes_total: 0 })
      .mockResolvedValueOnce({ plans: [{ plan_id: 1, price_kobo: price, state: "on_sale" }] });
    expect(await readSale(line, mockPlans[0])).toBe(expected);
  });
});
