import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { BalanceReconciliation } from "./BalanceReconciliation";

const hooks = vi.hoisted(() => ({ save: vi.fn(), check: vi.fn() }));
vi.mock("../../api/finance", () => ({
  useAccounts: () => ({ data: [{ id: "a", name: "Konto", currency: "PLN" }] }),
  useBalanceReconciliation: () => ({
    mutate: hooks.check,
    reset: vi.fn(),
    data: {
      day: "2026-12-03",
      currency: "PLN",
      ledger_minor: "100",
      statement_minor: "100",
      difference_minor: "0",
    },
  }),
  useSaveReconciliation: () => ({ mutate: hooks.save, reset: vi.fn() }),
  useReconciliationHistory: (account: string) => ({
    data: account
      ? [
          {
            id: "r",
            day: "2026-11-30",
            currency: "PLN",
            difference_minor: "0",
            stale: true,
          },
        ]
      : [],
  }),
}));

it("requires an explicit save and shows stale history for the selected account", () => {
  render(
    <MemoryRouter>
      <BalanceReconciliation onHistory={() => {}} />
    </MemoryRouter>,
  );
  expect(hooks.save).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Konto"), { target: { value: "a" } });
  expect(screen.getByText(/wymaga ponownego sprawdzenia/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Zapisz wynik" }));
  expect(hooks.save).toHaveBeenCalledWith({
    account: "a",
    day: "2026-12-03",
    statement_minor: "100",
  });
});
