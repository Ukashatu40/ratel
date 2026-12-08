import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect } from "vitest";
import { mockSims } from "../src/screens/sell-sim/mock";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import SellSimScreen from "../src/screens/sell-sim/SellSimScreen";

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
  await user.type(screen.getByRole("searchbox", { name: /search customers/i }), "fatima");
  await user.click(await screen.findByRole("button", { name: /fatima/i }, { timeout: 5000 }));
  await user.click(screen.getByRole("button", { name: /^continue$/i }));
};

describe("SIM and number step (mock mode)", () => {
  it("says why when the SIM's own number cannot be used, and does not go on without a number", async () => {
    const user = userEvent.setup();
    renderSellSim();
    await toSimStep(user);
    await user.type(await screen.findByLabelText(/last digits on the sim card/i), "0155");
    await user.click(await screen.findByRole("button", { name: new RegExp(mockSims[5].iccid) }, { timeout: 5000 }));
    expect(await screen.findByRole("alert", {}, { timeout: 5000 })).toHaveTextContent(/\+234 700 000 0155, is in use by another line/);
    expect(screen.getByRole("button", { name: /^continue$/i })).toBeDisabled();

    // The exception, said as one: another free number, found by its digits, with a note to write it on the pack.
    await user.click(screen.getByRole("button", { name: /use another number for this sim/i }));
    await user.type(screen.getByLabelText(/digits of another free number/i), "0152");
    await user.click(await screen.findByRole("button", { name: /\+234 700 000 0152/ }, { timeout: 5000 }));
    expect(await screen.findByText(/not the sim's own number/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^continue$/i })).toBeEnabled();
  }, 15000); // several server answers in a row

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

    const search = screen.getByRole("searchbox", { name: /search customers/i });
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

    const search = screen.getByRole("searchbox", { name: /search customers/i });
    await user.type(search, "fatima");

    const resultButton = await waitFor(
      () => screen.getByRole("button", { name: /fatima/i }),
      { timeout: 5000 }
    );
    await user.click(resultButton);

    const continueBtn = screen.getByRole("button", { name: /^continue$/i });
    expect(continueBtn).not.toBeDisabled();
  });

  it("sells a line end to end: create, the customer tops up, buy the plan, activate", async () => {
    const user = userEvent.setup();
    renderSellSim();

    await user.type(screen.getByRole("searchbox", { name: /search customers/i }), "fatima");
    await user.click(await screen.findByRole("button", { name: /fatima/i }, { timeout: 5000 }));
    await user.click(screen.getByRole("button", { name: /^continue$/i }));

    // One field finds the SIM by its last digits; its own number comes with it once the Desk has checked it is free.
    await user.type(await screen.findByLabelText(/last digits on the sim card/i), "0150");
    await user.click(await screen.findByRole("button", { name: new RegExp(mockSims[0].iccid) }, { timeout: 5000 }));
    expect(await screen.findByText("Free", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getAllByText("+234 700 000 0150").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: /^continue$/i }));

    await user.click(await screen.findByRole("radio", { name: /weekly 2gb/i }));
    await user.click(screen.getByRole("button", { name: /continue to review/i }));
    await user.click(screen.getByRole("button", { name: /^create line$/i }));

    expect(await screen.findByRole("heading", { name: /collect payment and activate/i }, { timeout: 5000 })).toBeInTheDocument();
    // Nothing can be bought or activated before the customer has paid.
    expect(screen.getByRole("button", { name: /^buy plan$/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^activate line$/i })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /simulate a card top-up/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^buy plan$/i })).toBeEnabled(), { timeout: 5000 });
    await user.click(screen.getByRole("button", { name: /^buy plan$/i }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^activate line$/i })).toBeEnabled(), { timeout: 5000 });
    await user.click(screen.getByRole("button", { name: /^activate line$/i }));

    expect(await screen.findByRole("heading", { name: /line activated/i }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText(/of which VAT/i)).toBeInTheDocument();
  });
});
