// The Network page against a contract-shaped body (tests/fixtures/contract, checked against contracts/openapi.yaml by
// tests/contract/test_desk_fixtures.py). Read only: it shows, it changes nothing.
import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import NetworkScreen from "../src/screens/network/NetworkScreen";
import { formatAgo as ago } from "../src/lib/format";
import { networkFromWire, type WireNetwork } from "../src/screens/network/contract";
import view from "./fixtures/contract/NetworkView.demo.json";
import dropView from "./fixtures/contract/NetworkView.volte-drop.json";
import { asStaff } from "./staff";

const fetchMock = vi.fn();
const realMode = () => { vi.stubEnv("MODE", "development"); vi.stubEnv("VITE_USE_MOCK", "false"); vi.stubGlobal("fetch", fetchMock); };
beforeEach(() => fetchMock.mockReset());
afterEach(() => { vi.unstubAllEnvs(); vi.stubEnv("VITE_USE_MOCK", "true"); vi.unstubAllGlobals(); });

const wrap = () => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(asStaff("Network Operations", <QueryClientProvider client={queryClient}><MemoryRouter><NetworkScreen /></MemoryRouter></QueryClientProvider>));
};

describe("network mapping", () => {
  it("maps the API's view, keeping unknown counters unknown", () => {
    const v = networkFromWire(view as WireNetwork);
    expect(v.enbs[2]).toEqual({ address: "198.51.100.8", site: "New site", up: null, since: null, lastSeen: null });
    expect(v.counters.volte_registered).toBeNull();
    expect(v.hosts[2]).toMatchObject({ host: "voice", stale: true });
  });

  it("says how long ago in words", () => {
    expect([ago(12), ago(125), ago(3 * 3600 + 120), ago(2 * 86_400)]).toEqual(["12 s ago", "2 min ago", "3 h 2 min ago", "2 d ago"]);
  });
});

describe("the Network page on the real API", () => {
  it("shows eNBs by state, silent VMs, unknown numbers as Not known, and no button that changes anything", async () => {
    realMode();
    fetchMock.mockImplementation(() => Promise.resolve(new Response(JSON.stringify(view), { status: 200, headers: { "Content-Type": "application/json" } })));
    wrap();
    expect(await screen.findByText("1 of 3")).toBeInTheDocument(); // eNBs up
    expect(screen.getByText("1 down")).toBeInTheDocument();
    const down = screen.getByText("198.51.100.7").closest("tr") as HTMLElement;
    expect(within(down).getByText("Down")).toBeInTheDocument();
    expect(within(screen.getByText("198.51.100.8").closest("tr") as HTMLElement).getByText("Never connected")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/voice has not reported since/);
    expect(screen.getAllByText("Not known").length).toBeGreaterThanOrEqual(2); // VoLTE and calls unknown
    expect(screen.getByText("failed")).toBeInTheDocument(); // a failed service is shown as it is
    expect(screen.queryAllByRole("button")).toEqual([]); // read only
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/v1\/network$/);
    expect(screen.queryByText(/lost their registration for calls/)).toBeNull(); // no drop in this view
  });

  it("shows in red when phones lost their registration for calls, with from, to, when and now", async () => {
    realMode();
    fetchMock.mockImplementation(() => Promise.resolve(new Response(JSON.stringify(dropView), { status: 200, headers: { "Content-Type": "application/json" } })));
    wrap();
    const alert = await screen.findByText(/lost their registration for calls/);
    const box = alert.closest("[role=alert]") as HTMLElement;
    expect(box).toHaveTextContent(/fell from 8 to 0 at/);
    expect(box).toHaveTextContent(/\(10 min ago\)/);
    expect(box).toHaveTextContent(/2 now/);
    expect(box).toHaveTextContent(/airplane-mode toggle/);
  });
});
