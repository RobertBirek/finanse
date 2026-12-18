import { Link } from "react-router-dom";
import { formatCalendarDate } from "../../../lib/date";
import { formatPLN } from "../../../lib/format";
import {
  debtOverview,
  statementMismatch,
  type DebtRow,
} from "./debtProjection";

function money(amount: number | null) {
  return amount !== null && Number.isSafeInteger(amount)
    ? formatPLN(amount) + " PLN"
    : "—";
}

function Obligation({ row, today }: { row: DebtRow; today: string }) {
  const past = row.dates.filter((i) => i.due_date < today);
  const next = row.dates.find((i) => i.due_date >= today);
  const sameDay = next
    ? row.dates.filter((i) => i.due_date === next.due_date)
    : [];
  return (
    <li className="grid gap-2 py-3 text-sm sm:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)_auto] sm:items-center">
      <div className="min-w-0 break-words">
        <p className="text-gray-300">{row.category}</p>
        <Link
          to={row.href}
          className="font-semibold underline underline-offset-4"
        >
          {row.title}
        </Link>
      </div>
      <div className="min-w-0 space-y-1">
        {past.length > 0 && (
          <details>
            <summary className="cursor-pointer font-semibold">
              {row.minimum ? "Minimum po terminie" : "Po terminie"} (
              {past.length}) ·{" "}
              {money(past.reduce((s, i) => s + i.remaining_pln, 0))}
            </summary>
            <ul className="pl-4">
              {past.map((i, index) => (
                <li key={index}>
                  {formatCalendarDate(i.due_date)} · {money(i.remaining_pln)}
                </li>
              ))}
            </ul>
          </details>
        )}
        {next && (
          <p>
            {row.minimum
              ? "Minimum"
              : sameDay.length > 1
                ? "Raty (" + sameDay.length + ")"
                : "Najbliższa rata"}{" "}
            · {formatCalendarDate(next.due_date)} ·{" "}
            {money(sameDay.reduce((n, i) => n + i.remaining_pln, 0))}
          </p>
        )}
        {row.ledgerDebt !== undefined && (
          <p>Dług według księgi · {money(row.ledgerDebt)}</p>
        )}
        {!!row.plans?.length && (
          <details>
            <summary className="cursor-pointer">
              Plany karty ({row.plans.length})
            </summary>
            <ul className="pl-4">
              {row.plans.map((plan, index) => (
                <li className="break-words" key={index}>
                  {plan.name} · pozostały kapitał{" "}
                  {money(plan.remaining_principal_pln)}
                </li>
              ))}
            </ul>
            <p>Nie doliczamy kapitału planów do zadłużenia karty.</p>
          </details>
        )}
        {row.notes.map((note) => (
          <p key={note} className="border-l-2 border-amber-500 pl-2">
            {note}
            {note === statementMismatch &&
              row.statementDifference !== undefined && (
                <> · {money(Math.abs(row.statementDifference))}</>
              )}
          </p>
        ))}
        {!row.dates.length && !row.notes.length && row.amount === 0 && (
          <p>Plan pokryty</p>
        )}
      </div>
      <strong className="break-all tabular-nums sm:text-right">
        {money(row.amount)}
      </strong>
    </li>
  );
}

type Props = Parameters<typeof debtOverview>[0] & { loading: boolean };
export function DebtOverview(props: Props) {
  const { today, loading, observations } = props;
  const result = debtOverview(props);
  const {
    rows,
    planned,
    arrears,
    cardDebt,
    next,
    last,
    forecast,
    reasons,
    incomplete,
    overlap,
  } = result;
  const metrics = [
    ["Pozostałe raty", money(planned)],
    ["Raty po terminie", money(arrears)],
    ["Zadłużenie kart", money(cardDebt)],
    ["Najbliższy termin", next ? formatCalendarDate(next) : "—"],
  ];
  return (
    <section
      aria-label="Centrum kontroli zadłużenia"
      className="card mb-4 space-y-4"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">Centrum kontroli zadłużenia</h2>
        <span className="text-sm text-gray-300">
          Stan na {formatCalendarDate(today)}
        </span>
      </div>
      {loading ? (
        <p>Ładowanie harmonogramów i sald…</p>
      ) : (
        <>
          {incomplete && (
            <p className="border-l-4 border-amber-500 pl-3 text-sm">
              {overlap
                ? "Kilka źródeł wskazuje ten sam rachunek."
                : "Dane są niepełne lub niespójne."}{" "}
              Sumy i prognoza są niedostępne.
            </p>
          )}
          {rows.length === 0 && !incomplete ? (
            <p>
              Brak aktywnych harmonogramów i wykazanego zadłużenia na rachunkach
              kredytowych.
            </p>
          ) : (
            <>
              <dl className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                {metrics.map(([title, value]) => (
                  <div key={title} className="rounded-lg bg-gray-800 p-3">
                    <dt className="text-sm text-gray-300">{title}</dt>
                    <dd className="mt-1 break-words text-lg font-semibold tabular-nums">
                      {value}
                    </dd>
                  </div>
                ))}
              </dl>
              <p className="text-sm">
                Raty obejmują pozostałe kwoty z umów i Allegro Pay wraz z
                kosztami. Terminy pochodzą z planów i ostatnich wyciągów kart.
                Rata może widnieć jako zaległa, dopóki nie przypiszesz wpłaty.
              </p>
              <ul
                aria-label="Rozliczenie zobowiązań"
                className="divide-y divide-gray-500/30"
              >
                {rows.map((row) => (
                  <Obligation key={row.key} row={row} today={today} />
                ))}
              </ul>
              {!incomplete && (
                <div className="border-t border-gray-500/30 pt-3 text-sm">
                  {forecast ? (
                    <p>
                      <strong>
                        Prognozowany koniec spłat ·{" "}
                        {formatCalendarDate(forecast)}
                      </strong>{" "}
                      przy terminowej spłacie według zapisanych planów i bez
                      nowych zobowiązań.
                    </p>
                  ) : (
                    <>
                      {last && (
                        <p>
                          Ostatni termin w harmonogramach ·{" "}
                          {formatCalendarDate(last)}
                        </p>
                      )}
                      <p>
                        {reasons
                          ? "Prognoza niedostępna. Do sprawdzenia – " +
                            reasons +
                            "."
                          : "Wszystkie zapisane raty są pokryte."}
                      </p>
                    </>
                  )}
                </div>
              )}
            </>
          )}
          {!!observations && (
            <p className="text-sm text-gray-300">
              Plany odczytane z wyciągów ({observations}) wymagają weryfikacji.
              Nie zwiększają sumy rat i nie wyznaczają daty końca spłat.
            </p>
          )}
        </>
      )}
    </section>
  );
}
