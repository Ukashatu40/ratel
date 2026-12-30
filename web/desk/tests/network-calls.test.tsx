// The Calls tab of the Network page (ADR 0021) against contract-shaped bodies: what the NOC is told when calls fail, when
// there is too little to judge, and when the figures cannot be trusted.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, useLocation } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import NetworkScreen from "../src/screens/network/NetworkScreen";
import type { AuthUser } from "../src/lib/authContext";
import network from "./fixtures/contract/NetworkView.demo.json";
import failing from "./fixtures/contract/NetworkCallsSummary.failing.json";
import page from "./fixtures/contract/NetworkCallPage.json";
import { asStaff } from "./staff";

const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const voice = (state: string | null, stale = false) => ({
  ...network,
  hosts: network.hosts.map((h) => (h.host === "voice" ? { ...h, stale, services: state ? [{ name: "ratel-meter-calls", state }] : [] } : h)),
});
const answers = { network: voice("active") as unknown, summary: failing as unknown, list: page as unknown };
const serve = (changes: Partial<typeof answers> = {}) => {
  const a = { ...answers, ...changes };
  fetchMock.mockImplementation((url: string) => {
    const body = url.includes("/calls/summary") ? a.summary : url.includes("/network/calls") ? a.list : a.network;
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
    const outgoing = screen.getAllByText("To another network").map((e) => e.closest("tr")).find((r) => r && within(r).queryAllByText("9").length === 2);
    expect(outgoing).toBeTruthy();
    expect(screen.getByRole("img")).toHaveAccessibleName(/0 got through, 9 did not/);
    expect(await screen.findByText(/last call record arrived 1 min ago/)).toBeInTheDocument();
  });

  it("lists both numbers, and an old call without a code as Not recorded", async () => {
    serve();
    open();
    const failed = (await screen.findByText("+234 800 000 0009")).closest("tr") as HTMLElement;
    expect(within(failed).getByText("Failed")).toBeInTheDocument();
    expect(within(failed).getByText("503")).toBeInTheDocument();
    const answered = screen.getByText("+234 700 000 0151").closest("tr") as HTMLElement;
    expect(within(answered).getByText("1m 00s")).toBeInTheDocument();
    expect(within(answered).getByText("Not recorded")).toBeInTheDocument();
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
    await screen.findByText("+234 800 000 0009");
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("Result"), "problems");
    await user.selectOptions(screen.getByLabelText("Type"), "outgoing");
    await user.type(screen.getByLabelText("Search calls by phone number"), "0800 000 0009{Enter}");
    await waitFor(() => expect(asked().at(-1)).toMatch(/period=day&end_reason=failed&end_reason=unavailable&type=outgoing&number=08000000009$/));
    expect(screen.getByTestId("address")).toHaveTextContent("?tab=calls&period=day&result=problems&type=outgoing");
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
    expect(await screen.findByText("+234 800 000 0009")).toBeInTheDocument();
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
    expect(asked().some((u) => u.includes("/network/calls"))).toBe(false);
  });
});
