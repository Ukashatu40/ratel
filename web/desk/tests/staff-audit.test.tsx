// Staff & Audit against the API's own shapes (ADR 0020): what is sent, what is shown once, and what is never kept.
import { readFileSync } from "node:fs";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthContext, type AuthUser } from "../src/lib/authContext";
import { LoginRoute } from "../src/components/layout/LoginRoute";
import SetPasswordScreen from "../src/screens/SetPasswordScreen";
import StaffScreen from "../src/screens/staff/StaffScreen";

const fixture = (name: string) => JSON.parse(readFileSync(`tests/fixtures/contract/${name}.json`, "utf8"));
const CODE = fixture("StaffWithSetupCode").setup_code as string;
interface Call { method: string; url: string; key?: string; body?: Record<string, unknown> }
let calls: Call[] = [];
let answers: Record<string, () => Response> = {};
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const refusal = (status: number, code: string, message: string) => json(status, { error: { code, message } });

beforeEach(() => {
  vi.stubEnv("VITE_USE_MOCK", "false");
  calls = [];
  answers = {
    "GET /v1/staff": () => json(200, fixture("StaffList")),
    "GET /v1/audit": () => json(200, fixture("AuditPage")),
    "POST /v1/staff": () => json(201, fixture("StaffWithSetupCode")),
    "POST /v1/staff/2/access": () => json(200, fixture("StaffList").staff[1]),
    "POST /v1/staff/2/password-reset": () => json(200, fixture("StaffWithSetupCode")),
    "POST /v1/auth/password": () => new Response(null, { status: 204 }),
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    calls.push({ method, url, key: (init.headers as Record<string, string>)["Idempotency-Key"], body: init.body ? JSON.parse(init.body as string) : undefined });
    return answers[`${method} ${url.split("?")[0]}`]();
  }));
});
afterEach(() => { vi.unstubAllGlobals(); vi.stubEnv("VITE_USE_MOCK", "true"); });

const posts = () => calls.filter((c) => c.method === "POST");
const show = (path = "/admin/audit", role: AuthUser["role"] = "Super Admin") => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <AuthContext.Provider value={{ user: { name: "Ada Admin", email: "ada@example.test", role }, ready: true, signIn: async () => {}, signOut: async () => {} }}>
      <QueryClientProvider client={queryClient}><MemoryRouter initialEntries={[path]}><Routes><Route path="/admin/audit" element={<StaffScreen />} /></Routes></MemoryRouter></QueryClientProvider>
    </AuthContext.Provider>);
  return { user: userEvent.setup(), queryClient };
};

describe("staff accounts", () => {
  const fillNew = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await screen.findByRole("button", { name: "Add staff member" }));
    const drawer = screen.getByRole("complementary", { name: "New staff account" });
    await user.type(within(drawer).getByLabelText("Full name"), "New Person");
    await user.type(within(drawer).getByLabelText(/^Email/), "new@example.test");
    await user.selectOptions(within(drawer).getByLabelText("Role"), "noc");
    await user.type(within(drawer).getByLabelText("Your own password"), "my own password");
    return { drawer, submit: within(drawer).getByRole("button", { name: "Add staff member" }) };
  };

  it("adds a person, shows the code once and keeps it nowhere", async () => {
    const { user, queryClient } = show();
    const { submit } = await fillNew(user);
    await user.click(submit);
    const dialog = await screen.findByRole("dialog", { name: /setup code for new person/i });
    expect(dialog).toHaveTextContent(CODE);
    expect(posts()[0].body).toEqual({ name: "New Person", email: "new@example.test", role: "noc", current_password: "my own password" });
    expect(posts()[0].key).toBeTruthy();
    await user.click(within(dialog).getByRole("button", { name: /i have saved the code/i }));
    await waitFor(() => expect(screen.queryByText(CODE)).not.toBeInTheDocument());
    const kept = JSON.stringify([queryClient.getQueryCache().getAll().map((q) => q.state.data), { ...localStorage }, { ...sessionStorage }]);
    expect(kept).not.toContain(CODE);
    expect(kept).not.toContain("my own password");
  });

  it("clears a wrong password, says so at the field, and repeats an unchanged request with the same key", async () => {
    const { user } = show();
    answers["POST /v1/staff"] = () => refusal(403, "wrong_password", "Your own password is not right.");
    const { drawer, submit } = await fillNew(user);
    await user.click(submit);
    expect(await within(drawer).findByText("Your own password is not right.")).toBeInTheDocument();
    const own = within(drawer).getByLabelText("Your own password");
    expect(own).toHaveValue("");
    expect(own).toHaveAttribute("aria-invalid", "true");
    answers["POST /v1/staff"] = () => { throw new TypeError("network"); };
    await user.type(own, "again");
    await user.click(submit);
    expect(await within(drawer).findByRole("alert")).toHaveTextContent(/could not reach the server/i);
    await user.type(within(drawer).getByLabelText("Full name"), "x"); // now it is another request
    await user.click(submit);
    await waitFor(() => expect(posts()).toHaveLength(3));
    expect(posts()[1].key).toBe(posts()[0].key);
    expect(posts()[2].key).not.toBe(posts()[0].key);
  });

  it("says how to get a new code when the server will not show it again", async () => {
    const { user } = show();
    answers["POST /v1/staff"] = () => json(201, { ...fixture("StaffWithSetupCode"), setup_code: null, setup_code_expires_at: null });
    await user.click((await fillNew(user)).submit);
    expect(await screen.findByRole("dialog")).toHaveTextContent(/reset password/i);
  });

  it("sends only what changed, with a reason", async () => {
    const { user } = show();
    await user.click(await screen.findByRole("button", { name: "Manage Bola Care" }));
    const drawer = screen.getByRole("complementary", { name: /bola care/i });
    const save = within(drawer).getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    await user.selectOptions(within(drawer).getByLabelText("Account"), "disabled");
    await user.click(save);
    expect(within(drawer).getByText("Say why, in a few words")).toBeInTheDocument();
    expect(posts()).toHaveLength(0);
    await user.type(within(drawer).getByLabelText(/^Reason/), "Left the company");
    await user.type(within(drawer).getByLabelText("Your own password"), "mine");
    await user.click(save);
    await waitFor(() => expect(posts()[0]?.body).toEqual({ active: false, reason: "Left the company", current_password: "mine" }));
    await waitFor(() => expect(drawer).not.toBeInTheDocument());
  });

  it("resets a password and shows the new code", async () => {
    const { user } = show();
    await user.click(await screen.findByRole("button", { name: "Manage Bola Care" }));
    await user.type(screen.getByLabelText(/^Reason/), "Forgot it");
    await user.type(screen.getByLabelText("Your own password"), "mine");
    await user.click(screen.getByRole("button", { name: "Reset password" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent(CODE);
    expect(posts()[0]).toMatchObject({ url: "/v1/staff/2/password-reset", body: { reason: "Forgot it", current_password: "mine" } });
  });

  it("offers an admin nothing on their own account, and an auditor no buttons at all", async () => {
    const { user } = show();
    await user.click(await screen.findByRole("button", { name: "Manage Ada Admin" }));
    expect(screen.getByText(/this is your own account/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Your own password")).not.toBeInTheDocument();
  });
  it("shows an auditor the accounts without any way to change them", async () => {
    show("/admin/audit", "Auditor");
    expect(await screen.findByText("Bola Care")).toBeInTheDocument();
    expect(screen.getByText("Locked")).toBeInTheDocument();
    expect(screen.getByText("Waiting for setup")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /manage|add staff/i })).not.toBeInTheDocument();
  });
});

describe("the audit log", () => {
  it("names who, what and which record, and goes on to older entries", async () => {
    const { user } = show("/admin/audit?tab=audit");
    expect(await screen.findByText("Role changed")).toBeInTheDocument();
    expect(screen.getByText("System (rating-job)")).toBeInTheDocument();
    expect(screen.getByText("Customer (USSD)")).toBeInTheDocument();
    expect(screen.getByText("Retire plan")).toBeInTheDocument(); // an action without its own label
    expect(screen.getAllByRole("link", { name: "Line 5" })[0]).toHaveAttribute("href", "/lines/5");
    answers["GET /v1/audit"] = () => json(200, { items: [{ ...fixture("AuditPage").items[0], entry_id: "staff-1", reason: "The oldest" }], next_cursor: null });
    await user.click(screen.getByRole("button", { name: "Show older entries" }));
    expect(await screen.findByText("The oldest")).toBeInTheDocument();
    expect(screen.getByText("Moved team")).toBeInTheDocument();
    expect(screen.getByText("That is everything.")).toBeInTheDocument();
    expect(calls.at(-1)?.url).toContain("cursor=1798000000000000.report.1");
  });

  it("asks for whole days in Lagos, the last one included, and one person", async () => {
    show("/admin/audit?tab=audit&area=line&by=2&from=2026-12-01&to=2026-12-01");
    await screen.findByText("Role changed");
    const q = new URL(calls.find((c) => c.url.startsWith("/v1/audit"))!.url, "http://x").searchParams;
    const start = Date.UTC(2026, 10, 30, 23) / 1000;
    expect(Object.fromEntries(q)).toEqual({ limit: "50", area: "line", staff_id: "2", from: String(start), to: String(start + 86_400) });
  });

  it("offers to try again when it fails, and to clear filters when nothing matches", async () => {
    answers["GET /v1/audit"] = () => refusal(500, "internal", "no");
    const { user } = show("/admin/audit?tab=audit&by=system");
    expect(await screen.findByText(/could not be loaded/i)).toBeInTheDocument();
    answers["GET /v1/audit"] = () => json(200, { items: [], next_cursor: null });
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No changes found.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(calls.at(-1)?.url).toBe("/v1/audit?limit=50"));
  });
});

describe("choosing a password", () => {
  const open = () => {
    render(
      <AuthContext.Provider value={{ user: null, ready: true, signIn: async () => {}, signOut: async () => {} }}>
        <MemoryRouter initialEntries={["/set-password"]}><Routes><Route path="/set-password" element={<SetPasswordScreen />} /><Route path="/login" element={<LoginRoute />} /></Routes></MemoryRouter>
      </AuthContext.Provider>);
    return userEvent.setup();
  };
  const fill = async (user: ReturnType<typeof userEvent.setup>, again = "a long new password") => {
    await user.type(screen.getByLabelText("Email"), "new@example.test");
    await user.type(screen.getByLabelText("Setup code"), ` ${CODE} `);
    await user.type(screen.getByLabelText("New password"), "a long new password");
    await user.type(screen.getByLabelText("New password again"), again);
    await user.click(screen.getByRole("button", { name: "Save password" }));
  };

  it("sends the code and goes to sign in", async () => {
    await fill(open());
    expect(await screen.findByText(/your password is set/i)).toBeInTheDocument();
    expect(posts()[0].body).toEqual({ email: "new@example.test", setup_code: CODE, password: "a long new password" });
  });

  it("does not send two different passwords, and explains a refused code", async () => {
    const user = open();
    await fill(user, "something else here");
    expect(screen.getByText("The two passwords are not the same")).toBeInTheDocument();
    expect(posts()).toHaveLength(0);
    answers["POST /v1/auth/password"] = () => refusal(401, "unauthorized", "no");
    await user.clear(screen.getByLabelText("New password again"));
    await user.type(screen.getByLabelText("New password again"), "a long new password");
    await user.click(screen.getByRole("button", { name: "Save password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/ask your admin for a new code/i);
  });
});
