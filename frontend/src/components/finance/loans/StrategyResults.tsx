import { formatCalendarDate } from "../../../lib/date";
import type { Outcome, Strategies } from "../../../api/repaymentStrategy";
import { formatPLN } from "../../../lib/format";

const month = (value: string) => value.slice(5) + "." + value.slice(0, 4);
const money = (value: number) => formatPLN(value) + " zł";

function Result({
  value,
  names,
  baseline,
  gap,
}: {
  value: Outcome;
  names: string[];
  baseline: boolean;
  gap?: number | null;
}) {
  if ("missing" in value)
    return (
      <p className="mt-3 font-semibold">
        W {month(value.month)} zabraknie {money(value.missing)} na wymagane
        raty. Zwiększ budżet.
      </p>
    );
  const rows = [
    ["Koniec spłaty", month(value.end_month)],
    ["Odsetki", money(value.interest)],
    ["Prowizje", money(value.fees)],
    ["Łącznie", money(value.total)],
  ];
  return (
    <>
      {!baseline && (
        <p className="my-2 font-semibold">
          {value.savings === null ? (
            "Brak porównania kosztów z powodu niedoboru w planie bazowym."
          ) : (
            <>
              {value.savings < 0 ? "Dodatkowy koszt" : "Oszczędność"}{" "}
              {money(Math.abs(value.savings))}
            </>
          )}
        </p>
      )}
      {!baseline && (
        <p>
          Nadpłaty z prowizjami w pierwszym miesiącu ·{" "}
          {money(value.first_month_extra_with_fees)}
        </p>
      )}
      {gap != null && (
        <p className="mt-2 font-semibold">
          {gap > 0
            ? "Do zachowania bufora zabraknie " + money(gap) + "."
            : "Odłożenie tej kwoty zachowuje bufor."}
        </p>
      )}
      <dl className="my-3">
        {rows.map(([key, text]) => (
          <div
            key={key}
            className="flex flex-wrap justify-between gap-x-2 py-1"
          >
            <dt>{key}</dt>
            <dd className="tabular-nums">{text}</dd>
          </div>
        ))}
      </dl>
      {!baseline && (
        <p>
          {value.first_extra === null
            ? "Brak nadpłat."
            : "Pierwsza nadpłata · " + names[value.first_extra]}
        </p>
      )}
      <h5 className="mt-3 font-semibold">Kolejność zamknięcia</h5>
      <ol className="list-decimal pl-5">
        {value.payoff.map((row) => (
          <li key={row.loan}>
            {names[row.loan]} · {month(row.month)}
          </li>
        ))}
      </ol>
    </>
  );
}

export function StrategyResults({
  plans,
  names,
}: {
  plans: Strategies;
  names: string[];
}) {
  const labels = {
    baseline: "Bez nadpłat",
    avalanche: "Lawina",
    snowball: "Śnieżna kula",
  };
  return (
    <section
      aria-label="Wyniki porównania"
      className="mt-4 grid gap-3 text-sm lg:grid-cols-3"
    >
      {plans.funding && (
        <p className="col-span-full">
          {plans.funding.available === null
            ? "Prognoza jest niepełna lub pomija zobowiązania. Nie można ocenić bufora."
            : "Do wypłaty " +
              formatCalendarDate(plans.funding.next_payday) +
              " możesz dziś odłożyć do " +
              money(plans.funding.available) +
              ". Uwzględniamy raty z prognozy tylko raz. To nie jest prognoza na cały okres spłaty."}
        </p>
      )}
      {(["baseline", "avalanche", "snowball"] as const).map((key) => (
        <article
          key={key}
          className="min-w-0 break-words rounded-xl border border-gray-600 p-4"
        >
          <h4 className="text-base font-semibold">{labels[key]}</h4>
          <Result
            gap={
              key === "baseline"
                ? undefined
                : plans.funding?.[
                    key === "avalanche" ? "avalanche_gap" : "snowball_gap"
                  ]
            }
            value={plans[key]}
            names={names}
            baseline={key === "baseline"}
          />
        </article>
      ))}
    </section>
  );
}
