import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { CashflowForecast as CashflowForecastData } from "../../api/finance";
import { CashflowForecast } from "./CashflowForecast";

function makeForecast(
  overrides: Partial<CashflowForecastData> = {},
): CashflowForecastData {
  return {
    last_payday: "2026-07-10",
    next_payday: "2026-08-10",
    opening_balance_pln: 100000,
    projected_balance_before_next_payday_pln: 50000,
    safe_daily_limit_pln: 17000,
    lowest_balance_pln: 42000,
    days: [{ date: "2026-08-01", projected_balance_pln: 46000 }],
    suggestions: [],
    budgets: {
      total_budget_pln: 80000,
      total_spent_pln: 48000,
      remaining_pln: 32000,
    },
    ...overrides,
  };
}

describe("CashflowForecast — budżety", () => {
  it("pokazuje limit, wydano i pozostało budżetu oraz pasek postępu", () => {
    render(
      <CashflowForecast
        forecast={makeForecast()}
        loading={false}
        error={false}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "Budżety w tym miesiącu" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Prognoza nie dodaje automatycznie rat/),
    ).toBeVisible();
    expect(screen.getByText("800,00 PLN")).toBeInTheDocument();
    expect(screen.getByText("480,00 PLN")).toBeInTheDocument();
    expect(screen.getByText("320,00 PLN")).toBeInTheDocument();

    const bar = screen.getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuenow", "60");
  });

  it("pokazuje ostrzeżenie gdy pozostało budżetu przekracza prognozowaną płynność", () => {
    render(
      <CashflowForecast
        forecast={makeForecast({
          projected_balance_before_next_payday_pln: 20000,
        })}
        loading={false}
        error={false}
      />,
    );

    expect(
      screen.getByText(
        /Budżety przekraczają prognozowaną płynność o 120,00 PLN/,
      ),
    ).toBeInTheDocument();
  });

  it("nie pokazuje ostrzeżenia gdy pozostało budżetu mieści się w prognozie", () => {
    render(
      <CashflowForecast
        forecast={makeForecast()}
        loading={false}
        error={false}
      />,
    );

    expect(
      screen.queryByText(/Budżety przekraczają prognozowaną płynność/),
    ).not.toBeInTheDocument();
  });

  it("pokazuje brak budżetów gdy limit wynosi zero", () => {
    render(
      <CashflowForecast
        forecast={makeForecast({
          budgets: {
            total_budget_pln: 0,
            total_spent_pln: 0,
            remaining_pln: 0,
          },
        })}
        loading={false}
        error={false}
      />,
    );

    expect(
      screen.getByText("Brak budżetów w tym miesiącu"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });

  it("does not promise a safe daily amount when obligations were excluded", () => {
    render(
      <CashflowForecast
        forecast={makeForecast({
          has_excluded_obligations: true,
          excluded_obligation_reasons: ["missing_due_date"],
        })}
        loading={false}
        error={false}
      />,
    );

    expect(screen.queryByText("Bezpiecznie dziennie")).not.toBeInTheDocument();
    expect(
      screen.getByText(/nie obejmuje wszystkich zobowiązań/i),
    ).toBeInTheDocument();
  });

  it("shows the available minimum without inventing a balance for a short horizon", () => {
    render(
      <CashflowForecast
        forecast={makeForecast({
          projected_balance_before_next_payday_pln: null,
          safe_daily_limit_pln: null,
          lowest_balance_before_payday: {
            date: "2026-08-01",
            projected_balance_pln: -5000,
          },
        })}
        loading={false}
        error={false}
      />,
    );

    expect(
      screen.getByText("Horyzont nie obejmuje całego okresu do wypłaty."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Najniższe saldo w dostępnym okresie").parentElement,
    ).toHaveTextContent("-50,00 PLN1.08.2026");
    expect(screen.queryByText(/Budżety przekraczają/)).not.toBeInTheDocument();
  });
});

it("retries a failed cashflow request", () => {
  const retry = vi.fn();
  render(<CashflowForecast loading={false} error onRetry={retry} />);
  fireEvent.click(screen.getByRole("button", { name: "Spróbuj ponownie" }));
  expect(retry).toHaveBeenCalledOnce();
});

it("shows one-off spending separately and dates the first shortfall", () => {
  const data = makeForecast({
    available_today_pln: 12345,
    first_shortfall: {
      date: "2026-08-11",
      missing_pln: 301,
      at_opening: false,
    },
  });
  const { rerender } = render(
    <CashflowForecast forecast={data} loading={false} error={false} />,
  );
  expect(screen.getByText("123,45 PLN")).toBeVisible();
  expect(
    screen.getByText(/Pierwszy niedobór.*11.08.2026.*3,01 PLN/),
  ).toBeVisible();
  rerender(
    <CashflowForecast
      forecast={{ ...data, has_excluded_obligations_before_payday: true }}
      loading={false}
      error={false}
    />,
  );
  expect(screen.queryByText("123,45 PLN")).not.toBeInTheDocument();
  expect(screen.getByText("Brak pełnych danych")).toBeVisible();
});

it("distinguishes a zero allowance from missing data", () => {
  render(
    <CashflowForecast
      forecast={makeForecast({
        available_today_pln: 0,
        first_shortfall: {
          date: "2026-08-01",
          missing_pln: 1,
          at_opening: true,
        },
      })}
      loading={false}
      error={false}
    />,
  );
  expect(screen.getByText("0,00 PLN")).toBeVisible();
  expect(screen.getByText(/Niedobór na otwarciu.*0,01 PLN/)).toBeVisible();
});
