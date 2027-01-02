// The Call records page (ADR 0023) against contract-shaped bodies: carriers compared, each call with its carrier and
// cost, the days it asks for, and the auditor's export with its reason.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, useLocation } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import CallRecordsScreen from "../src/screens/call-records/CallRecordsScreen";
import { exportBody, recordPageFromWire, recordQuery, recordsSummaryFromWire } from "../src/screens/call-records/contract";
import { addDays, daysBetween, PRESETS, rangeProblem, rangeWords, todayInLagos } from "../src/screens/call-records/days";
import type { AuthUser } from "../src/lib/authContext";
import page from "./fixtures/contract/CallRecordPage.json";
import summary from "./fixtures/contract/CallRecordsSummary.json";
import { asStaff } from "./staff";

const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const csv = () => new Response("started_at\r\n#rows,5\r\n", { status: 200, headers: { "Content-Type": "text/csv", "X-Ratel-Rows": "5", "X-Ratel-Sha256": "ab".repeat(32) } });
const answers = { summary: summary as unknown, list: { ...page, next_cursor: null } as unknown, export: csv as () => Response };
const serve = (changes: Partial<typeof answers> = {}) => {
  const a = { ...answers, ...changes };
  fetchMock.mockImplementation((url: string) => {
    if (url.includes("/call-records/export")) return Promise.resolve(a.export());
    const body = url.includes("/call-records/summary") ? a.summary : a.list;
    return Promise.resolve(body === null ? json({ error: { code: "x", message: "x" } }, 500) : json(body));
  });
};
const asked = (part: string) => fetchMock.mock.calls.map((c) => String(c[0])).filter((u) => u.includes(part));
const lists = () => asked("/call-records?");
const sums = () => asked("/call-records/summary?");
const last = (urls: string[]) => new URLSearchParams(urls.at(-1)!.split("?")[1]);

beforeEach(() => {
  fetchMock.mockReset();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-31T12:00:30Z")); // 13:00 on 31 December in Lagos
  vi.stubEnv("MODE", "development"); vi.stubEnv("VITE_USE_MOCK", "false"); vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllEnvs(); vi.stubEnv("VITE_USE_MOCK", "true"); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const Address = () => <output data-testid="address">{useLocation().search}</output>;
const open = (path = "/calls", role: AuthUser["role"] = "Network Operations") => render(asStaff(role,
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
    <MemoryRouter initialEntries={[path]}><CallRecordsScreen /><Address /></MemoryRouter>
  </QueryClientProvider>));
const carrier = async (name: string) => (await screen.findByRole("button", { name })).closest("tr") as HTMLElement;

describe("the Call records page", () => {
  it("asks for today and the six days before it, by the Lagos calendar", async () => {
    serve();
    open();
    await waitFor(() => expect(lists()).toHaveLength(1));
    for (const q of [last(lists()), last(sums())]) expect([q.get("first_day"), q.get("last_day")]).toEqual(["2026-12-25", "2026-12-31"]);
    expect(screen.getByRole("button", { name: "Last 7 days" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByRole("heading", { name: "Calls, 25 Dec 2026 to 31 Dec 2026" })).toBeInTheDocument();
  });

  it("puts the carriers side by side, with what each one itself answered", async () => {
    serve();
    open();
    const icn = await carrier("ICN");
    expect(within(icn).getByText("5")).toBeInTheDocument();
    expect(within(icn).getByText("40%")).toBeInTheDocument(); // 2 answered of 5 offered
    expect(within(icn).getByText("1m 46s")).toBeInTheDocument();
    expect(within(icn).getByText("0m 53s")).toBeInTheDocument(); // the average answered call
    expect(icn).toHaveTextContent("₦8.14");
    expect(icn).toHaveTextContent("2 calls: ICN answered 503 (no capacity or out of service)"); // not the 500 our call server saw
    expect(await carrier("No carrier")).toHaveTextContent("Ratelplus to Ratelplus, a wrong number, or the carrier was not recorded");
    const all = screen.getByRole("rowheader", { name: "All calls" }).closest("tr") as HTMLElement;
    expect(all).toHaveTextContent("57%");
    expect(all).toHaveTextContent("₦14.14");
    expect(screen.getByText(/1 call not rated yet: the rated totals leave it out\./)).toBeInTheDocument();
  });

  it("shows each call with its carrier, the carrier's own code, its cost and what was charged", async () => {
    serve();
    open();
    const refused = (await screen.findAllByText("+234 805 000 0007"))[1].closest("tr") as HTMLElement;
    expect(within(refused).getByText("ICN")).toBeInTheDocument();
    expect(within(refused).getByText("503")).toBeInTheDocument();
    expect(within(refused).getByText("Could not be reached")).toBeInTheDocument();
    expect(within(refused).getByText("500")).toBeInTheDocument();
    expect(within(refused).getByText("Outgoing")).toBeInTheDocument();
    expect(within(refused).getByText("Glo")).toBeInTheDocument(); // whose number it is, beside the carrier it went through
    const rows = screen.getAllByRole("row");
    const row = (text: string) => rows.find((r) => r.textContent?.includes(text)) as HTMLElement;
    expect(row("1m 01s")).toHaveTextContent("₦8.14");
    expect(within(row("1m 01s")).getByTitle("₦8.00 a minute, tariff 5")).toBeInTheDocument();
    expect(row("1m 01s")).toHaveTextContent("Not charged"); // charging is off: never shown as zero
    expect(row("0m 45s")).toHaveTextContent("Not rated yet");
    expect(row("Incoming")).toHaveTextContent("Nobody pays");
    expect(row("On-net")).toHaveTextContent("₦6.00");
    expect(within(row("On-net")).getByText("Ratelplus")).toBeInTheDocument();
    expect(within(row("On-net")).getAllByText("₦6.00")).toHaveLength(2); // rated and charged agree
  });

  it("narrows the calls to a chosen carrier and keeps every carrier's figures", async () => {
    serve();
    open();
    await userEvent.click(await screen.findByRole("button", { name: "ICN" }));
    await waitFor(() => expect(last(lists()).get("route")).toBe("ICN"));
    expect(sums().every((u) => !u.includes("route="))).toBe(true);
    expect(screen.getByTestId("address")).toHaveTextContent("?route=ICN");
    expect(screen.getByRole("heading", { name: /Calls through ICN/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "ICN" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "MKEL" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "No carrier" }));
    await waitFor(() => expect(last(lists()).get("route")).toBe("none"));
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(last(lists()).has("route")).toBe(false));
  });

  it("offers quick ranges and refuses days it cannot ask for", async () => {
    serve();
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Today" }));
    await waitFor(() => expect([last(lists()).get("first_day"), last(lists()).get("last_day")]).toEqual(["2026-12-31", "2026-12-31"]));
    await userEvent.click(screen.getByRole("button", { name: "Last month" }));
    await waitFor(() => expect([last(sums()).get("first_day"), last(sums()).get("last_day")]).toEqual(["2026-11-01", "2026-11-30"]));
    expect(screen.getByTestId("address")).toHaveTextContent("?range=last-month");
    const before = fetchMock.mock.calls.length;
    render(<></>);
    open("/calls?from=2026-12-31&to=2026-12-01");
    expect(await screen.findByText("The first day is after the last day.")).toBeInTheDocument();
    open("/calls?from=2026-01-01&to=2026-12-31");
    expect(await screen.findByText("Choose 92 days or fewer at a time.")).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(before); // neither was asked
  });

  it("searches by a number without putting it in the address, by its end or its start", async () => {
    serve();
    open();
    const box = await screen.findByLabelText("Search calls by phone number");
    await userEvent.type(box, "7150{Enter}");
    await waitFor(() => expect(last(lists()).get("number")).toBe("7150"));
    expect(last(sums()).get("number")).toBe("7150");
    expect(screen.getByTestId("address")).not.toHaveTextContent("7150");
    await userEvent.selectOptions(screen.getByLabelText("How the number is matched"), "starts");
    expect(await screen.findByText(/Type the start of a number as it is dialled/)).toBeInTheDocument(); // 7150 is not how a number starts
    await userEvent.clear(box);
    await userEvent.type(box, "0803{Enter}");
    await waitFor(() => expect(last(lists()).get("prefix")).toBe("0803"));
    expect(last(lists()).has("number")).toBe(false);
    await userEvent.selectOptions(screen.getByLabelText("Result"), "unavailable");
    await userEvent.selectOptions(screen.getByLabelText("Direction"), "outgoing");
    await userEvent.selectOptions(screen.getByLabelText("Network"), "Glo");
    await waitFor(() => expect(["end_reason", "type", "network"].map((k) => last(lists()).get(k))).toEqual(["unavailable", "outgoing", "glo"]));
    await waitFor(() => expect(last(sums()).get("network")).toBe("glo"));
    expect(screen.getByTestId("address")).toHaveTextContent("result=unavailable");
    expect(screen.getByTestId("address")).not.toHaveTextContent("0803");
  });

  it("loads older calls and says when there are none, or when it cannot tell", async () => {
    serve({ list: page });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Show older" }));
    await waitFor(() => expect(last(lists()).get("cursor")).toBe("1798718000:rec-out-ok"));
    render(<></>);
    serve({ list: { records: [], next_cursor: null }, summary: { ...summary, routes: [], totals: { calls: 0, answered: 0, seconds: 0, rated_kobo: 0, unrated: 0 } } });
    open("/calls?range=today");
    expect(await screen.findByText("No calls found.")).toBeInTheDocument();
    expect(screen.getByText("No calls in these days.")).toBeInTheDocument();
    serve({ list: null, summary: null });
    open("/calls?range=month");
    expect(await screen.findByText("The figures could not be loaded.")).toBeInTheDocument();
    expect(await screen.findByText("The calls could not be loaded.")).toBeInTheDocument();
  });

  it("says what the page cannot tell", async () => {
    serve();
    open();
    await userEvent.click(await screen.findByText("What this page cannot tell you"));
    expect(screen.getByText("Rated is not money taken.")).toBeInTheDocument();
    expect(screen.getByText("Our seconds are not a carrier's billed seconds.")).toBeInTheDocument();
  });
});

describe("the export", () => {
  const stubDownload = () => {
    const made = vi.fn(() => "blob:made");
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: made, revokeObjectURL: vi.fn() }));
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    return { made, clicked };
  };
  const sent = () => {
    const call = fetchMock.mock.calls.find((c) => String(c[0]).includes("/call-records/export"))!;
    return { init: call[1] as RequestInit, body: JSON.parse(String((call[1] as RequestInit).body)) as Record<string, unknown> };
  };

  it("is offered to an auditor only", async () => {
    serve();
    open("/calls", "Auditor");
    expect(await screen.findByRole("button", { name: "Export CSV" })).toBeInTheDocument();
    for (const role of ["Super Admin", "Network Operations"] as const) {
      render(<></>);
      open("/calls", role);
      await screen.findAllByRole("button", { name: "ICN" });
    }
    expect(screen.getAllByRole("button", { name: "Export CSV" })).toHaveLength(1);
  });

  it("needs a reason, sends the search with it and saves the file", async () => {
    serve();
    const { made, clicked } = stubDownload();
    open("/calls?route=ICN&result=unavailable", "Auditor");
    await screen.findByRole("button", { name: "ICN" });
    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    const dialog = screen.getByRole("dialog", { name: "Export call records", hidden: true });
    await waitFor(() => expect(dialog).toHaveTextContent("7 calls from 25 Dec 2026 to 31 Dec 2026, with the filters on the page,"));
    expect(last(sums()).get("route")).toBe("ICN"); // counted with the same search the file is made from
    expect(dialog).toHaveTextContent("recorded in the audit log");
    const go = within(dialog).getByRole("button", { name: "Export", hidden: true });
    expect(go).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Why is this export needed?"), " a ");
    expect(go).toBeDisabled(); // spaces are not a reason
    await userEvent.type(within(dialog).getByLabelText("Why is this export needed?"), "December  invoice from ICN");
    await userEvent.click(go);
    await waitFor(() => expect(clicked).toHaveBeenCalledTimes(1));
    const { init, body } = sent();
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["X-Ratel-Desk"]).toBe("1");
    expect(body).toEqual({ first_day: "2026-12-25", last_day: "2026-12-31", reason: "a December invoice from ICN", end_reason: ["unavailable"], route: "ICN" });
    expect(made).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(screen.queryByRole("dialog", { hidden: true })).toBeNull());
  });

  it("can take just one day, whatever days the page shows", async () => {
    serve();
    const { clicked } = stubDownload();
    open("/calls?range=month&type=outgoing", "Auditor");
    await userEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
    const dialog = screen.getByRole("dialog", { hidden: true });
    expect(within(dialog).getByLabelText(/The days on the page: 1 Dec 2026 to 31 Dec 2026/)).toBeChecked();
    await userEvent.click(within(dialog).getByLabelText("One day only"));
    const day = within(dialog).getByLabelText("Day");
    expect(day).toHaveValue("2026-12-31"); // starts on the last day the page shows
    await userEvent.clear(day);
    expect(within(dialog).getByText("Choose a day.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByLabelText("Why is this export needed?"), "one day for ICN");
    expect(within(dialog).getByRole("button", { name: "Export", hidden: true })).toBeDisabled(); // no day, no file
    await userEvent.type(day, "2027-01-02");
    expect(within(dialog).getByText("That day has not come yet.")).toBeInTheDocument();
    await userEvent.clear(day);
    await userEvent.type(day, "2026-12-30");
    await waitFor(() => expect(dialog).toHaveTextContent("7 calls from 30 Dec 2026, with the filters on the page,"));
    expect([last(sums()).get("first_day"), last(sums()).get("last_day")]).toEqual(["2026-12-30", "2026-12-30"]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Export", hidden: true }));
    await waitFor(() => expect(clicked).toHaveBeenCalledTimes(1));
    expect(sent().body).toEqual({ first_day: "2026-12-30", last_day: "2026-12-30", reason: "one day for ICN", type: "outgoing" });
    expect((clicked.mock.contexts[0] as HTMLAnchorElement).download).toBe("ratelplus-call-records-2026-12-30.csv");
    expect(screen.getByRole("button", { name: "This month" })).toHaveAttribute("aria-pressed", "true"); // the page did not move
  });

  it("keeps the dialog open and says why when the API refuses", async () => {
    serve({ export: () => json({ error: { code: "validation_error", message: "Invalid request. Fields: first_day, last_day (more than 200000 calls: ask for fewer days)" } }, 422) });
    const { clicked } = stubDownload();
    open("/calls", "Auditor");
    await userEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
    const dialog = screen.getByRole("dialog", { hidden: true });
    await userEvent.type(within(dialog).getByLabelText("Why is this export needed?"), "audit");
    await userEvent.click(within(dialog).getByRole("button", { name: "Export", hidden: true }));
    expect(await within(dialog).findByText(/Not exported: .*ask for fewer days/)).toBeInTheDocument();
    expect(clicked).not.toHaveBeenCalled();
  });
});

describe("the contract mapping", () => {
  it("maps a page of calls and the figures", () => {
    const mapped = recordPageFromWire(page);
    expect(mapped.nextCursor).toBe("1798718000:rec-out-ok");
    expect(mapped.items[3]).toMatchObject({ callId: "rec-out-503", network: "glo", route: "ICN", attempts: [{ carrier: "ICN", sipCode: 503 }], sipCode: 500, seconds: 0, rateKoboPerMin: 800, ratedKobo: 0, tariffRevision: 5, chargedKobo: null });
    const figures = recordsSummaryFromWire(summary);
    expect(figures.totals).toEqual({ calls: 7, answered: 4, seconds: 256, ratedKobo: 1414, unrated: 1 });
    expect(figures.routes[0].outcomes[0]).toEqual({ carrierCode: 503, sipCode: 500, endReason: "unavailable", calls: 2 });
    expect(figures.routes[2].route).toBeNull();
  });

  it("sends only the filters that are set", () => {
    const days = { firstDay: "2026-12-01", lastDay: "2026-12-31", endReasons: [] as never[] };
    expect(recordQuery(days)).toBe("first_day=2026-12-01&last_day=2026-12-31");
    expect(recordQuery({ ...days, endReasons: ["failed", "unavailable"], type: "outgoing", network: "mtn", route: "none", prefix: "0803" }, "c:1"))
      .toBe("first_day=2026-12-01&last_day=2026-12-31&end_reason=failed&end_reason=unavailable&type=outgoing&network=mtn&route=none&prefix=0803&cursor=c%3A1");
    expect(exportBody(days, "why")).toEqual({ first_day: "2026-12-01", last_day: "2026-12-31", reason: "why" });
    expect(exportBody({ ...days, network: "mtn", number: "08030000009" }, "why")).toMatchObject({ network: "mtn", number: "08030000009" });
  });
});

describe("Lagos days", () => {
  it("knows today in Lagos an hour before midnight UTC", () => {
    expect(todayInLagos(new Date("2026-12-31T22:59:59Z"))).toBe("2026-12-31");
    expect(todayInLagos(new Date("2026-12-31T23:00:00Z"))).toBe("2027-01-01");
  });

  it("works out the quick ranges across a month and a year", () => {
    const range = (key: string, today: string) => PRESETS.find((p) => p.key === key)!.range(today);
    expect(range("week", "2027-01-03")).toEqual({ firstDay: "2026-12-28", lastDay: "2027-01-03" });
    expect(range("month", "2027-01-15")).toEqual({ firstDay: "2027-01-01", lastDay: "2027-01-15" });
    expect(range("last-month", "2027-01-15")).toEqual({ firstDay: "2026-12-01", lastDay: "2026-12-31" });
    expect(range("last-month", "2028-03-31")).toEqual({ firstDay: "2028-02-01", lastDay: "2028-02-29" });
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(daysBetween("2026-12-01", "2026-12-31")).toBe(31);
  });

  it("says why a range cannot be asked for", () => {
    expect(rangeProblem({ firstDay: "2026-12-01", lastDay: "2026-12-31" })).toBeNull();
    expect(rangeProblem({ firstDay: "2026-10-01", lastDay: "2026-12-31" })).toBeNull(); // 92 days
    expect(rangeProblem({ firstDay: "2026-09-30", lastDay: "2026-12-31" })).toMatch(/92 days or fewer/);
    expect(rangeProblem({ firstDay: "2026-12-31", lastDay: "2026-12-01" })).toMatch(/after the last/);
    expect(rangeProblem({ firstDay: "", lastDay: "2026-12-01" })).toBe("Choose both days.");
    expect(rangeProblem({ firstDay: "2026-02-30", lastDay: "2026-03-01" })).toBe("Choose both days.");
    expect(rangeWords({ firstDay: "2026-12-31", lastDay: "2026-12-31" })).toBe("31 Dec 2026");
  });
});
