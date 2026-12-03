import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import api from "../../lib/api";
import { FinanceScenario } from "./FinanceScenario";

vi.mock("../../lib/api", () => ({ default: { get: vi.fn(), post: vi.fn() } }));

beforeEach(() => vi.clearAllMocks());

it("uses an editable dated NBP rate and reports installments outside the forecast", async () => {
  vi.mocked(api.get).mockResolvedValue({
    data: { rate: "4.25", effective_date: "2026-11-30", source: "nbp" },
  });
  vi.mocked(api.post).mockResolvedValue({
    data: {
      baseline_minimum: { date: "2026-12-01", projected_balance_pln: 10000 },
      scenario_minimum: { date: "2026-12-01", projected_balance_pln: 5000 },
      first_negative_date: null,
      opening_balance_negative: false,
      next_payday: "2026-12-10",
      forecast_start: "2026-12-01",
      forecast_end: "2026-12-05",
      excluded_obligation_reasons: ["recurring_amount_unknown"],
      covers_day_before_payday: false,
      installments_outside_forecast: 1,
    },
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <FinanceScenario />
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByText("Symulator wydatku i rat"));
  fireEvent.change(screen.getByLabelText("Data pierwszej raty"), {
    target: { value: "2026-12-01" },
  });
  fireEvent.change(screen.getByLabelText("Kwota"), {
    target: { value: "10,01" },
  });
  fireEvent.change(screen.getByLabelText("Waluta"), {
    target: { value: "EUR" },
  });
  expect(await screen.findByText(/2026-11-30/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Użyj kursu" }));
  fireEvent.change(screen.getByLabelText("Kurs EUR/PLN"), {
    target: { value: "4,3" },
  });
  fireEvent.change(screen.getByLabelText("Liczba rat"), {
    target: { value: "2" },
  });
  fireEvent.change(screen.getByLabelText("Prowizja (PLN)"), {
    target: { value: "1,25" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Oblicz wariant" }));
  await waitFor(() =>
    expect(api.post).toHaveBeenCalledWith("/finance/cashflow/scenario", {
      expense_date: "2026-12-01",
      amount_minor: 1001,
      currency: "EUR",
      installments: 2,
      fx_rate: "4.3",
      fee_pln_minor: 125,
    }),
  );
  expect(
    await screen.findByText(/Poza horyzontem prognozy pozostaje rat: 1/),
  ).toBeInTheDocument();
  expect(
    screen.getByText(/Prognoza pomija część zobowiązań/),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Kwota"), { target: { value: "20" } });
  expect(
    screen.queryByText(/Poza horyzontem prognozy pozostaje rat/),
  ).not.toBeInTheDocument();
});
