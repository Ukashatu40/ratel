import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect } from "vitest";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthContext, type AuthUser } from "../src/lib/authContext";
import CustomersScreen from "../src/screens/customers/CustomersScreen";

function renderCustomers(role: AuthUser["role"], entry = "/customers?kyc=pending") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const auth = { user: { name: "Test Staff", email: "staff@example.test", role }, ready: true, signIn: async () => {}, signOut: async () => {} };
  return render(
    <AuthContext.Provider value={auth}>
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[entry]}>
          <CustomersScreen />
        </MemoryRouter>
      </QueryClientProvider>
    </AuthContext.Provider>,
  );
}

const openFirst = async (user: ReturnType<typeof userEvent.setup>) => {
  const names = await within(screen.getByRole("table")).findAllByRole("button", {}, { timeout: 5000 }); // once the rows are in
  await user.click(names[0]); // the name opens the customer
};

describe("Customers (mock mode)", () => {
  it("has no NIN column in the list, as the API's list has none", async () => {
    renderCustomers("Super Admin");
    await screen.findAllByRole("row", {}, { timeout: 5000 });
    expect(screen.queryByRole("columnheader", { name: /nin/i })).not.toBeInTheDocument();
  });

  it("lets an admin approve a pending customer, after a confirmation", async () => {
    const user = userEvent.setup();
    renderCustomers("Super Admin");
    await openFirst(user);
    await user.click(await screen.findByRole("button", { name: /^approve$/i }, { timeout: 5000 }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/cannot be taken back here/i)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: /^approve identity$/i }));
    expect(await screen.findByText(/decision has already been recorded/i, {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("does not reject without a reason", async () => {
    const user = userEvent.setup();
    renderCustomers("Super Admin");
    await openFirst(user);
    await user.click(await screen.findByRole("button", { name: /^reject$/i }, { timeout: 5000 }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: /^reject identity$/i });
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/reason \(required\)/i), "Name does not match");
    expect(confirm).toBeEnabled();
    await user.click(within(dialog).getByRole("button", { name: /^cancel$/i })); // nothing is recorded on Cancel
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^approve$/i })).toBeInTheDocument();
  });

  it("tells an agent that only an admin decides KYC, and offers no buttons", async () => {
    const user = userEvent.setup();
    renderCustomers("Customer Care");
    await openFirst(user);
    expect(await screen.findByText(/only an admin decides kyc/i, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^approve$/i })).not.toBeInTheDocument();
  });
});
