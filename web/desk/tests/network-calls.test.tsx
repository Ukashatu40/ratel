// The Calls tab of the Network page (ADR 0021) against contract-shaped bodies: what the NOC is told when calls fail, when
// there is too little to judge, and when the figures cannot be trusted.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, useLocation } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import NetworkScreen from "../src/screens/network/NetworkScreen";
import { callTypeWords } from "../src/screens/network/callWords";
import type { AuthUser } from "../src/lib/authContext";
import network from "./fixtures/contract/NetworkView.demo.json";
import failing from "./fixtures/contract/NetworkCallsSummary.failing.json";
import page from "./fixtures/contract/NetworkCallPage.json";
import live from "./fixtures/contract/NetworkLiveCalls.json";
import { asStaff } from "./staff";

const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const voice = (state: string | null, stale = false) => ({
  ...network,
  hosts: network.hosts.map((h) => (h.host === "voice" ? { ...h, stale, services: state ? [{ name: "ratel-meter-calls", state }] : [] } : h)),
});
const answers = { network: voice("active") as unknown, summary: failing as unknown, list: page as unknown, live: live as unknown };
const serve = (changes: Partial<typeof answers> = {}) => {
  const a = { ...answers, ...changes };
  fetchMock.mockImplementation((url: string) => {
    const body = url.includes("/calls/live") ? a.live : url.includes("/calls/summary") ? a.summary : url.includes("/network/calls") ? a.list : a.network;
    return Promise.resolve(body === null ? json({ error: { code: "x", message: "x" } }, 500) : json(body));
  });
};
const asked = () => fetchMock.mock.calls.map((c) => String(c[0]));

beforeEach(() => { fetchMock.mockReset(); vi.stubEnv("MODE", "development"); vi.stubEnv("VITE_USE_MOCK", "false"); vi.stubGlobal("fetch", fetchMock); });
afterEach(() => { vi.unstubAllEnvs(); vi.stubEnv("VITE_USE_MOCK", "true"); vi.unstubAllGlobals(); });

const Address = () => <output data-testid="address">{useLocation().search}</output>;
const open = (path = "/network?tab=calls", role: AuthUser["role"] = "Network Operations") => render(asStaff(role,
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={[path]}><NetworkScreen /><Address /></MemoryRouter>
  </QueryClientProvider>));

describe("the Calls tab", () => {
  it("says calls are failing, where and with which code", async () => {
    serve();
    open();
    expect(await screen.findByText("Calls are failing.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("9 of 14 calls in the last 30 minutes did not get through");
    const mtn = screen.getByRole("rowheader", { name: "MTN" }).closest("tr") as HTMLElement;
    expect(within(mtn).getAllByRole("cell").map((c) => c.textContent)).toEqual(["77 did not get through", "0"]);
    expect(screen.getByRole("rowheader", { name: "Ratelplus to Ratelplus" }).closest("tr")).toHaveTextContent(/5$/);
    expect(screen.queryByRole("rowheader", { name: "Airtel" })).toBeNull(); // no calls, no row
    expect(screen.getByText(/moved to another network still shows the first one/)).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAccessibleName(/0 got through, 11 did not/);
    expect(await screen.findByText(/last call record arrived 1 min ago/)).toBeInTheDocument();
  });

  it("lists both numbers, and an old call without a code as Not recorded", async () => {
    serve();
    open();
    const failed = (await screen.findByText("+234 803 000 0009")).closest("tr") as HTMLElement;
    expect(within(failed).getByText("Failed")).toBeInTheDocument();
    expect(within(failed).getByText("503")).toBeInTheDocument();
    expect(within(failed).getByText("To MTN")).toBeInTheDocument();
    const answered = screen.getByText("+234 700 000 0151").closest("tr") as HTMLElement;
    expect(within(answered).getByText("Ratelplus to Ratelplus")).toBeInTheDocument();
    expect(within(answered).getByText("1m 00s")).toBeInTheDocument();
    expect(within(answered).getByText("Not recorded")).toBeInTheDocument();
  });

  it("sets a wrong number apart: its reason on the call, its own row, never MTN or unknown", async () => {
    serve();
    open();
    const call = (await screen.findByText("8030000009")).closest("tr") as HTMLElement;
    expect(within(call).getByText("Wrong number dialled")).toBeInTheDocument();
    expect(within(call).getByText("No 0 in front")).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "Wrong number dialled" }).closest("tr")).toHaveTextContent(/dialled2$/);
    expect(screen.getByText(/never towards "Calls are failing"/)).toBeInTheDocument();
    await userEvent.setup().selectOptions(screen.getByLabelText("Type"), "Wrong number dialled");
    await waitFor(() => expect(asked().at(-1)).toContain("type=wrong_number"));
  });

  it("does not call few calls healthy", async () => {
    serve({ summary: { ...failing, health: { state: "too_few", minutes: 30, calls: 2, not_reached: 2 } } });
    open();
    expect(await screen.findByText(/Only 2 calls in the last 30 minutes: too few to say/)).toBeInTheDocument();
    expect(screen.queryByText("Calls are failing.")).toBeNull();
  });

  it.each([
    [voice("active", true), /voice VM is silent/],
    [voice("failed"), /ratel-meter-calls\) is failed/],
    [voice(null), /does not report the service/],
    [null, /could not check/],
  ])("warns that the figures may be old when the collector is not known to run (%#)", async (state, words) => {
    serve({ network: state });
    open();
    expect(await screen.findByText(words)).toBeInTheDocument();
    expect(screen.getByText("These figures may be out of date.")).toBeInTheDocument();
  });

  it("asks for what the filters say, and keeps the number out of the address", async () => {
    serve();
    open("/network?tab=calls&period=day");
    await screen.findByText("+234 803 000 0009");
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("Result"), "problems");
    await user.selectOptions(screen.getByLabelText("Type"), "outgoing");
    await user.selectOptions(screen.getByLabelText("Network"), "MTN");
    await user.type(screen.getByLabelText("Search calls by phone number"), "0803 000 0009{Enter}");
    await waitFor(() => expect(asked().at(-1)).toMatch(/period=day&end_reason=failed&end_reason=unavailable&type=outgoing&network=mtn&number=08030000009$/));
    expect(screen.getByTestId("address")).toHaveTextContent("?tab=calls&period=day&result=problems&type=outgoing&network=mtn");
    const before = asked().length;
    await user.clear(screen.getByLabelText("Search calls by phone number"));
    await user.type(screen.getByLabelText("Search calls by phone number"), "Ada{Enter}");
    expect(await screen.findByText("Type at least 4 digits, numbers only.")).toBeInTheDocument();
    expect(asked().slice(before).some((u) => u.includes("Ada"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByTestId("address")).toHaveTextContent("?tab=calls&period=day");
  });

  it("loads older calls from the cursor", async () => {
    serve();
    open();
    await userEvent.setup().click(await screen.findByRole("button", { name: "Show older" }));
    await waitFor(() => expect(asked().some((u) => u.includes("cursor=1794999400%3Afx-1"))).toBe(true));
  });

  it("keeps the list when the figures fail, and says so for each", async () => {
    serve({ summary: null });
    open();
    expect(await screen.findByText("The figures could not be loaded.")).toBeInTheDocument();
    expect(await screen.findByText("+234 803 000 0009")).toBeInTheDocument();
  });

  it("says so when there are no calls", async () => {
    serve({ list: { records: [], next_cursor: null } });
    open();
    expect(await screen.findByText("No calls found.")).toBeInTheDocument();
  });

  it("is not there, nor asked for, without the permission", async () => {
    serve();
    render(asStaff("Super Admin",
      <QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={["/network?tab=calls"]}><NetworkScreen /></MemoryRouter></QueryClientProvider>, ["view_network"]));
    expect(await screen.findByText("eNBs up")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Calls" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "Live calls" })).toBeNull();
    expect(asked().some((u) => u.includes("/network/calls"))).toBe(false);
  });
});

describe("the words for a call", () => {
  it.each([
    ["outgoing", "mtn", "To MTN"], ["incoming", "t2", "From T2 (9mobile)"], ["incoming", "landline", "From a landline"],
    ["outgoing", "international", "To a number outside Nigeria"], ["incoming", "unknown", "From an unknown network"],
    ["on_net", null, "Ratelplus to Ratelplus"], ["other", null, "Short code or unknown"], ["wrong_number", null, "Wrong number dialled"],
  ] as const)("%s, %s: %s", (type, network, words) => expect(callTypeWords(type, network)).toBe(words));
});

describe("the Live calls tab", () => {
  const figure = (label: string) => screen.getAllByText(label).map((e) => e.closest(".figure")).find(Boolean) as HTMLElement;

  it("shows who is on a call now, for how long, and the most at once", async () => {
    serve();
    open("/network?tab=live");
    const row = (await screen.findByText("+234 803 000 0009")).closest("tr") as HTMLElement;
    expect(within(row).getByText("1m 00s")).toBeInTheDocument();
    expect(within(row).getByText("To MTN")).toBeInTheDocument();
    expect(figure("To other networks")).toHaveTextContent("MTN 1");
    expect(within(figure("Calls now")).getByText("2")).toBeInTheDocument();
    expect(within(figure("From other networks")).getByText("0")).toBeInTheDocument();
    expect(screen.getByText(/As the voice VM saw it 20 s ago/)).toBeInTheDocument();
    expect(await screen.findByText(/At most 3 at the same moment in the last hour/)).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAccessibleName(/: 3; .*: 1$/);
  });

  it("marks a call past 2 hours as one that may be over, and no other", async () => {
    const [first, second] = live.records;
    serve({ live: { ...live, records: [{ ...first, answered_at: 1795000000 - 7201 }, { ...second, answered_at: 1795000000 - 7200 }] } });
    open("/network?tab=live");
    const row = (await screen.findByText("+234 803 000 0009")).closest("tr") as HTMLElement;
    expect(within(row).getByText("May be over")).toBeInTheDocument();
    expect(within(row).getByText(/120m 01s/)).toBeInTheDocument();
    expect(screen.getAllByText("May be over")).toHaveLength(1);
  });

  it.each([
    [1794999000, /last sent its live calls 16 min ago/],
    [null, /has never sent its live calls/],
  ])("says it does not know when the voice VM is silent, never zero (%#)", async (reported_at, words) => {
    serve({ live: { generated_at: 1795000000, reported_at, calls: null, by_type: [], by_network: [], records: [] } });
    open("/network?tab=live");
    expect(await screen.findByRole("alert")).toHaveTextContent(words);
    expect(screen.queryByText("Calls now")).toBeNull();
    expect(screen.queryByText("Nobody is on a call.")).toBeNull();
  });

  it("says nobody is on a call when that is what the voice VM says", async () => {
    serve({ live: { ...live, calls: 0, by_type: live.by_type.map((t) => ({ ...t, calls: 0 })), by_network: [], records: [] } });
    open("/network?tab=live");
    expect(await screen.findByText("Nobody is on a call.")).toBeInTheDocument();
    expect(within(figure("Calls now")).getByText("0")).toBeInTheDocument();
  });

  it("says how many there are when the list is cut", async () => {
    serve({ live: { ...live, calls: 205 } });
    open("/network?tab=live");
    expect(await screen.findByText("The latest 2 of 205 calls.")).toBeInTheDocument();
  });

  it("keeps the busiest moments when the live list fails, and asks for the chosen period", async () => {
    serve({ live: null });
    open("/network?tab=live");
    expect(await screen.findByText("The calls going on now could not be loaded.")).toBeInTheDocument();
    await userEvent.setup().click(await screen.findByRole("tab", { name: "Last 7 days" }));
    await waitFor(() => expect(asked().some((u) => u.endsWith("/calls/summary?period=week"))).toBe(true));
    expect(screen.getByTestId("address")).toHaveTextContent("?tab=live&period=week");
  });

  it("gives the Network tab the same number, with a link to the list", async () => {
    serve({ network: { ...network, counters: { ...network.counters, calls_active: 4 } } });
    open("/network");
    const link = await screen.findByRole("link", { name: "Calls in progress" });
    expect(link).toHaveAttribute("href", "/network?tab=live");
    await waitFor(() => expect(within(link.closest(".figure") as HTMLElement).getByText("2")).toBeInTheDocument());
  });
});
