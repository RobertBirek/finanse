import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import api from "../../lib/api";
import { MonthlyComparison } from "./MonthlyComparison";

vi.mock("../../lib/api", () => ({ default: { get: vi.fn() } }));

it("requests the selected month and links each trend point to its own report", async () => {
  const row = {
    month: 12,
    year: 2026,
    income_pln: 10000,
    expense_pln: 5000,
    net_pln: 5000,
  };
  vi.mocked(api.get).mockResolvedValue({
    data: {
      current: { ...row, month: 1, year: 2027 },
      previous: row,
      expense_delta_pln: 1000,
      expense_delta_percent: null,
      trend: [row],
      categories: [
        {
          category_id: "c1",
          name: "Dom",
          current_pln: 300,
          previous_pln: 200,
          delta_pln: 100,
        },
      ],
    },
  });
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MemoryRouter>
        <MonthlyComparison month={1} year={2027} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole("link", { name: "12/2026" })).toHaveAttribute(
    "href",
    "/finances/reports?month=12&year=2026",
  );
  const categoryLink = screen.getByRole("link", {
    name: "Wybrany miesiąc: Dom",
  });
  expect(categoryLink.getAttribute("href")).toContain(
    "include_descendants=false",
  );
  expect(categoryLink.getAttribute("href")).toContain("date_from=2027-01-01");
  expect(
    screen
      .getByRole("link", { name: "Poprzedni miesiąc: Dom" })
      .getAttribute("href"),
  ).toContain("date_from=2026-12-01");
  expect(api.get).toHaveBeenCalledWith("/finance/reports/monthly-comparison", {
    params: { month: 1, year: 2027 },
  });
  expect(screen.queryByText(/%/)).not.toBeInTheDocument();
});
