import { useState } from "react";
import { useCashflowComparison } from "../../api/financeCashflow";
import { formatCalendarDate } from "../../lib/date";
import { formatPLN } from "../../lib/format";
import { ShortfallText } from "./LiquiditySummary";

export function CashflowComparison() {
  const [open, setOpen] = useState(false);
  return (
    <section className="mt-6 border-t border-gray-800 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-white">
            Płynność na 30, 60 i 90 dni
          </h3>
          <p className="text-sm text-gray-400">
            Porównanie od dziś nie zmienia ustawień prognozy.
          </p>
        </div>
        <button
          type="button"
          className="btn-secondary"
          aria-expanded={open}
          aria-controls="cashflow-comparison"
          onClick={() => setOpen(!open)}
        >
          {open ? "Zwiń porównanie" : "Porównaj okresy"}
        </button>
      </div>
      <div id="cashflow-comparison" hidden={!open}>
        {open && <ComparisonResults />}
      </div>
    </section>
  );
}

function ComparisonResults() {
  const query = useCashflowComparison();
  if (query.isError)
    return (
      <div className="mt-4" role="alert">
        Nie udało się pobrać porównania.{" "}
        <button
          className="btn-secondary"
          type="button"
          onClick={() => void query.refetch()}
        >
          Spróbuj ponownie
        </button>
      </div>
    );
  if (!query.data || query.isFetching)
    return (
      <p className="mt-4" role="status">
        Obliczam prognozę…
      </p>
    );
  return (
    <ul className="mt-4 grid gap-3 lg:grid-cols-3">
      {query.data.map((row) => (
        <li
          key={row.days}
          className="min-w-0 rounded-lg border border-gray-700 p-4 text-sm [overflow-wrap:anywhere]"
        >
          <h4 className="flex flex-wrap items-baseline justify-between gap-1">
            <strong className="text-base">{row.days} dni</strong>
            <span className="text-xs text-gray-400">
              do {formatCalendarDate(row.end_date)}
            </span>
          </h4>
          <dl className="mt-3 tabular-nums">
            <dt className="text-xs text-gray-400">Saldo końcowe</dt>
            <dd className="text-xl font-semibold">
              {formatPLN(row.closing_balance_pln)} PLN
            </dd>
            <dt className="mt-2 text-xs text-gray-400">Najniższe saldo</dt>
            <dd>{formatPLN(row.lowest_balance_pln)} PLN</dd>
          </dl>
          {row.first_shortfall ? (
            <p className="mt-3 text-red-400">
              <ShortfallText value={row.first_shortfall} />
            </p>
          ) : (
            !row.has_exclusions && (
              <p className="mt-3 text-green-400">
                Bez prognozowanego niedoboru
              </p>
            )
          )}
          {row.has_exclusions && (
            <p className="mt-3 text-amber-300">
              Szacunek pomija część zobowiązań.
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}
