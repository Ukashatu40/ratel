// SIM and number stock against contract-shaped bodies (tests/fixtures/contract, checked against contracts/openapi.yaml by
// tests/contract/test_desk_fixtures.py): the Numbers and SIMs tabs read, and an admin adds numbers and SIMs.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import StockScreen from "../src/screens/stock/StockScreen";
import { numbersFromWire, simBatchesFromWire, type WireNumberInventory, type WireSimBatches } from "../src/screens/stock/contract";
import { expandRange, parseList, toStored } from "../src/screens/stock/numbers";
import inventory from "./fixtures/contract/NumberInventory.json";
import batches from "./fixtures/contract/SimBatchList.json";
import summary from "./fixtures/contract/SimStockSummary.json";
import added from "./fixtures/contract/StockAdded.json";
import type { AuthUser } from "../src/lib/authContext";
import { asStaff } from "./staff";

const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
const realMode = () => { vi.stubEnv("MODE", "development"); vi.stubEnv("VITE_USE_MOCK", "false"); vi.stubGlobal("fetch", fetchMock); };
beforeEach(() => fetchMock.mockReset());
afterEach(() => { vi.unstubAllEnvs(); vi.stubEnv("VITE_USE_MOCK", "true"); vi.unstubAllGlobals(); });

const answer = (input: unknown, init?: RequestInit) => {
  const url = String(input);
  if (init?.method === "POST") return json(added);
  if (url.includes("/v1/stock/numbers/inventory")) return json(inventory);
  if (url.endsWith("/v1/stock/sims/summary")) return json(summary);
  if (url.endsWith("/v1/stock/sims/batches")) return json(batches);
  return json({ error: { code: "not_found", message: "Unknown resource." } }, 404);
};
const wrap = (tab: "sims" | "numbers", role: AuthUser["role"] = "Super Admin") => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(asStaff(role, <QueryClientProvider client={queryClient}><MemoryRouter initialEntries={[`/inventory?tab=${tab}`]}><StockScreen /></MemoryRouter></QueryClientProvider>));
};
const posts = (path: string) => fetchMock.mock.calls.filter(([url, init]) => String(url).endsWith(path) && init?.method === "POST");

describe("typing numbers", () => {
  it("takes the forms people use and keeps the stored form", () => {
    expect(["02064730100", "+234 206 473 0100", "2342064730100", "0206-473-0100"].map(toStored)).toEqual(Array(4).fill("2342064730100"));
    expect(["2064730100", "020647301", "+44 20 7946 0000", "abc"].map(toStored)).toEqual([null, null, null, null]);
  });

  it("expands a range, both ends included, and refuses a backwards or oversized one", () => {
    expect(expandRange("02064730098", "02064730101").numbers).toEqual(["2342064730098", "2342064730099", "2342064730100", "2342064730101"]);
    expect(expandRange("02064730101", "02064730100").problem).toMatch(/before the first/);
    expect(expandRange("02064730000", "02064749999").problem).toMatch(/at most 10,000/);
  });

  it("reads a list one per line and names the entry that is wrong, never echoing it", () => {
    expect(parseList("02064730100\n+234 206 473 0101, 2342064730102").numbers).toHaveLength(3);
    expect(parseList("02064730100\n0206473").problem).toBe("Entry 2 is not a full number. Use 0206..., +234 206... or 234206....");
    expect(parseList("02064730100\n2342064730100").problem).toMatch(/Entry 2 repeats/);
  });
});

describe("stock mapping", () => {
  it("maps the inventory and the batches from the contract's shape", () => {
    const page = numbersFromWire(inventory as WireNumberInventory);
    expect(page.counts).toEqual({ all: 3, available: 1, in_use: 1, quarantined: 1 });
    expect(page.items[0]).toEqual({ msisdn: "2347009990000", state: "in_use", availableFromEpoch: null });
    expect(simBatchesFromWire(batches as WireSimBatches)[1]).toEqual({ batch: "TEST-LAB-1", firstAddedAt: 1793997600, total: 26, inStock: 20, inUse: 6 });
  });
});

describe("the Numbers tab on the real API", () => {
  it("lists numbers as people read them and searches with the typed form", async () => {
    realMode();
    const user = userEvent.setup();
    fetchMock.mockImplementation(answer);
    wrap("numbers");
    expect(await screen.findByText("+234 700 999 0001")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Available (1)" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Search numbers"), "0700");
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("q=0700"))).toBe(true));
    const url = String(fetchMock.mock.calls.at(-1)?.[0]);
    expect(url).toContain("/v1/stock/numbers/inventory?");
    expect(url).toContain("page_size=10");
  });

  it("lets an admin add a range, sent as every number in the stored form", async () => {
    realMode();
    const user = userEvent.setup();
    fetchMock.mockImplementation(answer);
    wrap("numbers");
    await user.click(await screen.findByRole("button", { name: "Add numbers" }));
    await user.click(await screen.findByRole("tab", { name: "A range" }));
    await user.type(screen.getByLabelText("First number"), "02064730100");
    await user.type(screen.getByLabelText("Last number"), "02064730199");
    expect(screen.getByText("100 numbers, +234 206 473 0100 to +234 206 473 0199")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add 100 numbers" }));
    await waitFor(() => expect(posts("/v1/stock/numbers/import")).toHaveLength(1));
    const [, init] = posts("/v1/stock/numbers/import")[0];
    const body = JSON.parse(init.body);
    expect(body.numbers).toHaveLength(100);
    expect([body.numbers[0], body.numbers[99]]).toEqual(["2342064730100", "2342064730199"]);
    expect(await screen.findByRole("status")).toHaveTextContent("Added 98 numbers; 2 already in stock.");
  });

  it("shows the API's refusal, and adds nothing when a number is not typed in full", async () => {
    realMode();
    const user = userEvent.setup();
    fetchMock.mockImplementation((url: string, init?: RequestInit) =>
      init?.method === "POST" ? json({ error: { code: "invalid_stock", message: "1 number(s) are outside Ratelplus's ranges (2342064730). Nothing was added." } }, 422) : answer(url, init));
    wrap("numbers");
    await user.click(await screen.findByRole("button", { name: "Add numbers" }));
    await user.type(await screen.findByLabelText("Number"), "0206473");
    expect(screen.getByRole("alert")).toHaveTextContent("Type the number in full");
    expect(screen.getByRole("button", { name: "Add number" })).toBeDisabled();
    await user.clear(screen.getByLabelText("Number"));
    await user.type(screen.getByLabelText("Number"), "08031234567");
    await user.click(screen.getByRole("button", { name: "Add number" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("outside Ratelplus's ranges");
  });

  it("does not offer adding to customer care, who still see the numbers", async () => {
    realMode();
    fetchMock.mockImplementation(answer);
    wrap("numbers", "Customer Care");
    expect(await screen.findByText("+234 700 999 0001")).toBeInTheDocument();
    expect(screen.queryByText("Add numbers")).not.toBeInTheDocument();
  });
});

describe("the SIMs tab on the real API", () => {
  it("shows the counts and the batches", async () => {
    realMode();
    fetchMock.mockImplementation(answer);
    wrap("sims");
    expect(await screen.findByText("TEST-LAB-1")).toBeInTheDocument();
    expect(await screen.findByText("21")).toBeInTheDocument();
    expect(screen.getByText("Import a SIM batch")).toBeInTheDocument();
  });

  it("imports a file of ICCID, IMSI and batch, and refuses a file with a key column unread", async () => {
    realMode();
    const user = userEvent.setup();
    fetchMock.mockImplementation(answer);
    wrap("sims");
    const input = (await screen.findByText(/Drop the SIM batch file/)).closest("label")?.querySelector("input") as HTMLInputElement;
    await user.upload(input, new File(["iccid,imsi,batch,ki\n892340000099900001,621009999900001,TEST,00\n"], "keys.csv", { type: "text/csv" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("secret key column");
    await user.upload(input, new File(["iccid,imsi,batch\n892340000099900001,621009999900001,TEST-A\n"], "sims.csv", { type: "text/csv" }));
    await user.click(await screen.findByRole("button", { name: "Import 1 SIMs" }));
    await waitFor(() => expect(posts("/v1/stock/sims/import")).toHaveLength(1));
    expect(JSON.parse(posts("/v1/stock/sims/import")[0][1].body)).toEqual({ sims: [{ iccid: "892340000099900001", imsi: "621009999900001", batch: "TEST-A" }] });
    expect(await screen.findByRole("status")).toHaveTextContent("Added 98 SIMs; 2 already in stock.");
  });

  it("does not offer importing to customer care", async () => {
    realMode();
    fetchMock.mockImplementation(answer);
    wrap("sims", "Customer Care");
    expect(await screen.findByText("TEST-LAB-1")).toBeInTheDocument();
    expect(screen.queryByText("Import a SIM batch")).not.toBeInTheDocument();
    expect(screen.getByText("Only an admin adds SIMs to stock.")).toBeInTheDocument();
  });
});
