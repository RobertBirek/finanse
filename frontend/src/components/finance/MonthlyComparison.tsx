import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import api from "../../lib/api";
import { formatPLN } from "../../lib/format";
import { QueryFeedback } from "../QueryFeedback";
import { financePeriodSearch } from "./useFinancePeriod";

interface Totals {
  month: number;
  year: number;
  income_pln: number;
  expense_pln: number;
  net_pln: number;
}
interface Comparison {
  current: Totals;
  previous: Totals;
  expense_delta_pln: number;
  expense_delta_percent: number | null;
  trend: Totals[];
  categories: {
    category_id: string;
    name: string;
    current_pln: number;
    previous_pln: number;
    delta_pln: number;
  }[];
}

export function MonthlyComparison({
  month,
  year,
}: {
  month: number;
  year: number;
}) {
  const query = useQuery({
    queryKey: ["finance", "monthly-comparison", { month, year }],
    queryFn: async () =>
      (
        await api.get<Comparison>("/finance/reports/monthly-comparison", {
          params: { month, year },
        })
      ).data,
  });
  return (
    <section className="card mb-6">
      <h2 className="font-semibold">Porównanie miesięcy</h2>
      <QueryFeedback
        loading={query.isLoading}
        error={query.isError}
        errorMessage="Nie udało się porównać miesięcy."
        onRetry={query.refetch}
      >
        {query.data && (
          <>
            <p>
              Zmiana wydatków względem poprzedniego miesiąca:{" "}
              {formatPLN(query.data.expense_delta_pln)} PLN
              {query.data.expense_delta_percent !== null && (
                <>
                  {" "}
                  (
                  {query.data.expense_delta_percent.toLocaleString("pl-PL", {
                    maximumFractionDigits: 1,
                  })}
                  %)
                </>
              )}
            </p>
            {query.data.categories.length > 0 && (
              <ul aria-label="Zmiany wydatków według kategorii">
                {query.data.categories.map((category) => (
                  <li key={category.category_id}>
                    <strong>{category.name}</strong>
                    {" · "}
                    <Link
                      className="underline"
                      aria-label={`Poprzedni miesiąc: ${category.name}`}
                      to={categoryHref(
                        query.data.previous.month,
                        query.data.previous.year,
                        category.category_id,
                      )}
                    >
                      {formatPLN(category.previous_pln)} PLN
                    </Link>
                    {" → "}
                    <Link
                      className="underline"
                      aria-label={`Wybrany miesiąc: ${category.name}`}
                      to={categoryHref(month, year, category.category_id)}
                    >
                      {formatPLN(category.current_pln)} PLN
                    </Link>
                    {" · zmiana "}
                    {formatPLN(category.delta_pln)} PLN
                  </li>
                ))}
              </ul>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Ostatnie sześć miesięcy</caption>
                <thead>
                  <tr>
                    <th>Miesiąc</th>
                    <th>Przychody</th>
                    <th>Wydatki</th>
                    <th>Bilans</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.trend.map((row) => (
                    <tr key={row.year * 12 + row.month}>
                      <th>
                        <Link
                          className="underline"
                          to={`/finances/reports${financePeriodSearch(row)}`}
                        >
                          {row.month}/{row.year}
                        </Link>
                      </th>
                      <td>{formatPLN(row.income_pln)} PLN</td>
                      <td>{formatPLN(row.expense_pln)} PLN</td>
                      <td>{formatPLN(row.net_pln)} PLN</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </QueryFeedback>
    </section>
  );
}

function categoryHref(month: number, year: number, categoryId: string): string {
  const start = `${year}-${String(month).padStart(2, "0")}-01`;
  const end = `${year}-${String(month).padStart(2, "0")}-${String(new Date(year, month, 0).getDate()).padStart(2, "0")}`;
  const params = new URLSearchParams({
    month: String(month),
    year: String(year),
    category_id: categoryId,
    include_descendants: "false",
    budget_accounts_only: "true",
    date_basis: "purchase",
    date_from: start,
    date_to: end,
  });
  return `/finances/transactions?${params}`;
}
