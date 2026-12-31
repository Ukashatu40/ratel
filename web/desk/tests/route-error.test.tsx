// A page that throws while it is drawn is replaced by a plain note: no stack trace, no API body, and a way on.
import { render, screen } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RouteError } from "../src/components/layout/RouteError";
import { formatDateShort, weekdayShort } from "../src/lib/format";

afterEach(() => vi.restoreAllMocks());

function Broken(): never {
  throw new Error("secret-detail-from-the-server at internal/path.ts:12");
}

describe("a page that fails", () => {
  it("shows a note with a way on, and none of the error's details", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const router = createMemoryRouter([{ errorElement: <RouteError />, children: [{ path: "/", element: <Broken /> }] }]);
    render(<RouterProvider router={router} />);
    expect(await screen.findByRole("heading", { name: "This page could not be shown" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload the page" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the first page" })).toHaveAttribute("href", "/");
    expect(document.body.textContent).not.toMatch(/secret-detail|internal\/path/);
    expect(logged).toHaveBeenCalled(); // the details are kept for whoever investigates
  });
});

describe("dates from the API", () => {
  it("shows a date it cannot read as it came, without throwing", () => {
    expect(weekdayShort("2026-12-08")).toBe("Tue");
    expect(formatDateShort("2026-12-08")).toBe("8 Dec");
    expect(weekdayShort("string")).toBe("string");
    expect(formatDateShort("")).toBe("");
  });
});
