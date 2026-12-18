import type { MonthlyPlan } from "../../../api/repaymentStrategy";
import { formatCalendarDate } from "../../../lib/date";
import { formatPLN } from "../../../lib/format";

const issues = {
  month: "Wybierz bieżący miesiąc po opłaceniu wszystkich rat.",
  incomplete: "Brakuje pełnej prognozy sald. Nie można ustalić limitu.",
  excluded:
    "Prognoza pomija część zobowiązań. Sprawdź je przed planowaniem nadpłat.",
  reserve: "Saldo nie pokrywa bufora i wydatków nawet bez nadpłat.",
  shortfall:
    "Budżet nie wystarcza na wymagane raty. Sprawdź niedobór w porównaniu.",
};
const labels = {
  avalanche: "Lawina",
  snowball: "Śnieżna kula",
  baseline: "Bez nadpłat",
};

export function MonthlyResults({
  plan,
  names,
}: {
  plan: MonthlyPlan;
  names: string[];
}) {
  const { issue, choice, through, limiting_day, limit, plans, interest_saved } =
    plan;
  if (issue)
    return (
      <p role="alert" className="mt-4">
        {issues[issue]} {limiting_day && formatCalendarDate(limiting_day)}
      </p>
    );
  if (
    !choice ||
    !through ||
    limit === null ||
    !plans ||
    interest_saved === null
  )
    return null;
  const outcome = plans[choice];
  if ("missing" in outcome) return null;
  return (
    <section
      aria-label="Plan nadpłat"
      className="mt-4 space-y-3 rounded-xl border border-gray-600 p-4 text-sm"
    >
      <h3 className="font-semibold">Najniższy koszt · {labels[choice]}</h3>
      <p>
        Prognoza do {formatCalendarDate(through)}. Liczba pełnych miesięcy od
        następnego miesiąca wynosi {plan.months}. Limit z prognozy i budżetu to{" "}
        {formatPLN(limit)} zł miesięcznie z prowizjami
        {limiting_day
          ? " (ograniczenie z " + formatCalendarDate(limiting_day) + ")"
          : ""}
        . Wymagane raty mają pierwszeństwo. Po tym okresie symulacja obejmuje
        tylko raty.
      </p>
      {choice === "baseline" ? (
        <p>
          Przy tym limicie żadna z dwóch strategii nie zmniejsza kosztu po
          prowizjach.
        </p>
      ) : (
        <>
          <p>
            {choice === "avalanche"
              ? "Najpierw najwyższa stopa."
              : "Najpierw najmniejszy kapitał."}{" "}
            Oszczędność na odsetkach {formatPLN(interest_saved)} zł, po
            prowizjach {formatPLN(outcome.savings ?? 0)} zł względem spłaty bez
            nadpłat. Przy jednakowym zysku obu strategii pokazujemy lawinę.
          </p>
          <ol className="list-decimal space-y-2 pl-5">
            {plan.payments.map((p) => (
              <li key={p.month + "-" + p.loan} className="break-words">
                {p.month} · {names[p.loan]} · nadpłata {formatPLN(p.principal)}{" "}
                zł + prowizja {formatPLN(p.fee)} zł
              </li>
            ))}
          </ol>
        </>
      )}
      <p>
        Wynik zależy od kompletności prognozy i potwierdzonych założeń. Przed
        każdą nadpłatą przelicz plan ponownie.
      </p>
    </section>
  );
}
