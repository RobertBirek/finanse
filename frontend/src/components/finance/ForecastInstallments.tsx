import type { CashflowForecast } from "../../api/finance";
import { loanForecastNotice } from "../../lib/cashflowForecast";
import { formatCalendarDate } from "../../lib/date";
import { formatPLN } from "../../lib/format";

export function ForecastInstallments({
  forecast,
  compact = false,
}: {
  forecast: CashflowForecast;
  compact?: boolean;
}) {
  if (!forecast.loan_installments) {
    return <p className="mt-3 text-sm">{loanForecastNotice}</p>;
  }
  const rows = forecast.loan_installments.filter(
    (row) => !compact || row.due_date < forecast.next_payday,
  );
  if (!rows.length) return null;
  const included = rows.filter((row) => row.status === "included").length;
  const count = (
    <span>
      Uwzględnione raty: {included} z {rows.length}
      {included !== rows.length && " · Sprawdź pominięte raty"}
    </span>
  );
  if (compact) return <p className="mt-3 text-sm">{count}</p>;
  const names = new Map(
    forecast.suggestions.map((item) => [item.source_key, item.name]),
  );
  return (
    <details
      className="mt-4 border-t border-gray-700 pt-3 text-sm"
      open={included !== rows.length}
    >
      <summary className="cursor-pointer font-medium">{count}</summary>
      <p className="mt-2 text-xs text-gray-400">
        Od dziś do końca prognozy. Kwoty uwzględniają spłaty przypisane do rat.
        Sprawdź w umowie, czy wszystkie wpłaty są przypisane.
      </p>
      <ul className="mt-2 divide-y divide-gray-700">
        {rows.map((row) => (
          <li
            key={row.installment_id}
            className="py-2 [overflow-wrap:anywhere]"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-1">
              <a
                className="underline underline-offset-2"
                href={`/finances/loans?loan=${encodeURIComponent(row.loan_id)}`}
              >
                {row.loan_name} · {formatCalendarDate(row.due_date)}
              </a>
              <span className="font-mono">
                {formatPLN(row.remaining_pln)} PLN
              </span>
            </div>
            {row.status === "included" ? (
              <span className="text-xs text-gray-400">W prognozie</span>
            ) : (
              <p className="mt-1 text-xs text-amber-300">
                {row.status === "possible_duplicate"
                  ? "Raty nie doliczono. Sprawdź, czy obejmuje ją wydatek w prognozie: " +
                    row.possible_sources
                      .map((key) => names.get(key) ?? "wydatek")
                      .join(", ")
                  : "Raty nie doliczono. Sprawdź, czy konto spłaty jest aktywnym kontem budżetowym w PLN."}
              </p>
            )}
          </li>
        ))}
      </ul>
    </details>
  );
}
