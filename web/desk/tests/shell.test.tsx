// The shared foundation (docs/desk-design-system.md): the shell's account menu and search, and the parts every screen
// uses: a line's state in words, the action menu, and the note that says an action worked.
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { AppShell } from "../src/components/layout/AppShell";
import { Menu, MenuItem } from "../src/components/Menu";
import { ToastProvider } from "../src/components/Toast";
import { useToast } from "../src/components/toastContext";
import { StateBadge } from "../src/components/ui";
import { AuthContext, type AuthUser } from "../src/lib/authContext";

const staff: AuthUser = { name: "Test Staff", email: "staff@example.test", role: "Super Admin" };
const Where = () => { const l = useLocation(); return <p data-testid="where">{l.pathname + l.search}</p>; };
const shell = (signOut = vi.fn(async () => {})) => {
  render(
    <AuthContext.Provider value={{ user: staff, ready: true, signIn: async () => {}, signOut }}>
      <MemoryRouter><Routes><Route element={<AppShell />}><Route path="*" element={<Where />} /></Route></Routes></MemoryRouter>
    </AuthContext.Provider>,
  );
  return signOut;
};

describe("the account menu", () => {
  it("opens on a click on the name and does not sign out", async () => {
    const user = userEvent.setup();
    const signOut = shell();
    await user.click(screen.getByRole("button", { name: "Account: Test Staff" }));
    expect(signOut).not.toHaveBeenCalled();
    const menu = screen.getByRole("menu");
    expect(menu).toHaveTextContent("staff@example.test");
    expect(menu).toHaveTextContent("Super Admin");
  });

  it("signs out only from its Sign out item", async () => {
    const user = userEvent.setup();
    const signOut = shell();
    await user.click(screen.getByRole("button", { name: "Account: Test Staff" }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(signOut).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape and gives the focus back to the name", async () => {
    const user = userEvent.setup();
    const signOut = shell();
    const name = screen.getByRole("button", { name: "Account: Test Staff" });
    await user.click(name);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(name).toHaveFocus();
    expect(signOut).not.toHaveBeenCalled();
  });
});

describe("the shell", () => {
  it("groups the menu by the work each page belongs to", () => {
    shell();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("group").map((g) => g.getAttribute("aria-label"))).toEqual(["Daily work", "Catalogue and stock", "Money", "Administration"]);
    expect(within(within(nav).getByRole("group", { name: "Money" })).getAllByRole("link").map((l) => l.textContent)).toContain("Airtime & ledger");
  });

  it("puts the cursor in the search on a slash, and searches the lines", async () => {
    const user = userEvent.setup();
    shell();
    await user.keyboard("/");
    const box = screen.getByRole("searchbox", { name: "Search lines" });
    expect(box).toHaveFocus();
    await user.keyboard("0100{Enter}");
    expect(screen.getByTestId("where")).toHaveTextContent("/lines?q=0100");
  });

  it("keeps the labels of the menu when it shows icons only", async () => {
    const user = userEvent.setup();
    shell();
    await user.click(screen.getByRole("button", { name: "Show the menu as icons only" }));
    expect(screen.getByRole("link", { name: "Lines" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show the menu's labels" })); // put the choice back for the next test
  });
});

describe("a line's state", () => {
  it("is written in words, never the API's own name", () => {
    render(<><StateBadge state="out_of_data" /><StateBadge state="awaiting_activation" /></>);
    expect(screen.getByText("Out of data")).toBeInTheDocument();
    expect(screen.getByText("Awaiting activation")).toBeInTheDocument();
    expect(screen.queryByText(/out_of_data|awaiting_activation/)).not.toBeInTheDocument();
  });

  it("keeps red for a suspended line only", () => {
    const { container } = render(<><StateBadge state="suspended" /><StateBadge state="out_of_data" /><StateBadge state="expired" /></>);
    expect(Array.from(container.querySelectorAll(".line-state")).map((e) => e.className)).toEqual(["line-state line-state--red", "line-state line-state--amber", "line-state line-state--amber"]);
  });
});

describe("the action menu", () => {
  it("moves through its items with the arrow keys and closes after a choice", async () => {
    const user = userEvent.setup();
    const second = vi.fn();
    render(<Menu label="Actions for a line" trigger="Actions"><MenuItem onSelect={() => {}}>First</MenuItem><MenuItem onSelect={second}>Second</MenuItem></Menu>);
    await user.click(screen.getByRole("button", { name: "Actions for a line" }));
    expect(screen.getByRole("menuitem", { name: "First" })).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "Second" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(second).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });
});

describe("the note that an action worked", () => {
  const Ask = ({ kind }: { kind?: "error" }) => { const toast = useToast(); return <button onClick={() => toast("Line suspended", kind)}>go</button>; };

  it("is read out, and goes away by itself", () => {
    vi.useFakeTimers();
    try {
      render(<ToastProvider><Ask /></ToastProvider>);
      act(() => screen.getByRole("button", { name: "go" }).click());
      expect(screen.getByRole("status")).toHaveTextContent("Line suspended");
      act(() => { vi.advanceTimersByTime(5000); });
      expect(screen.queryByRole("status")).not.toBeInTheDocument();
    } finally { vi.useRealTimers(); }
  });

  it("stays when it is an error, until it is dismissed", () => {
    vi.useFakeTimers();
    try {
      render(<ToastProvider><Ask kind="error" /></ToastProvider>);
      act(() => screen.getByRole("button", { name: "go" }).click());
      act(() => { vi.advanceTimersByTime(60_000); });
      expect(screen.getByRole("alert")).toHaveTextContent("Line suspended");
      act(() => screen.getByRole("button", { name: "Dismiss" }).click());
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    } finally { vi.useRealTimers(); }
  });
});
