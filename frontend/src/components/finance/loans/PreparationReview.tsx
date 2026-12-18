import type { Preparation } from "../../../api/repaymentStrategy";
import { formatCalendarDate } from "../../../lib/date";

const problems = {
  incomplete: "Prognoza jest niepełna. Odśwież dane kredytów.",
  excluded: "Prognoza pomija część zobowiązań. Sprawdź planowane wydatki.",
  review: "Uzgodnij wskazane raty i przygotuj plan ponownie.",
  few: "Porównanie wymaga co najmniej dwóch kredytów do spłaty.",
  many: "Liczba aktywnych kredytów przekracza zakres symulatora.",
};
const reasons = {
  schedule:
    "Brak spójnego harmonogramu bankowego z kapitałem po racie za bieżący miesiąc.",
  partial: "Rata jest pokryta tylko częściowo. Sprawdź przypisane wpłaty.",
  unpaid:
    "Brakuje pełnej spłaty do końca bieżącego miesiąca. Sprawdź terminy i wpłaty.",
  advance:
    "Rata z przyszłym terminem jest już opłacona. Zweryfikuj harmonogram.",
  forecast: "Terminy, kwoty lub liczba rat różnią się od prognozy.",
  duplicate: "Możliwy duplikat raty i wydatku cyklicznego.",
  account: "Sprawdź dostępność rachunku spłaty w budżecie.",
  settled: "Wszystkie raty pokryte. Pominięto w symulacji.",
};
export function PreparationReview({ draft }: { draft: Preparation }) {
  return (
    <section
      aria-label="Weryfikacja harmonogramów"
      className="my-4 space-y-2 rounded-xl border border-gray-600 p-3 text-sm"
    >
      <h3 className="font-semibold">
        Aktywne umowy · prognoza do {formatCalendarDate(draft.through)}
      </h3>
      <ul className="space-y-2">
        {draft.loans.map((loan) => (
          <li key={loan.id} className="break-words">
            <strong>{loan.name}</strong> ·{" "}
            {loan.issue
              ? reasons[loan.issue]
              : "Raty zgodne z prognozą (" + loan.checked + ")"}
          </li>
        ))}
      </ul>
      {draft.issue ? (
        <p role="alert" className="font-semibold">
          {problems[draft.issue]}
        </p>
      ) : (
        <p>
          Sprawdź stopy i prowizje odczytane z harmonogramów. Jeśli umowa lub
          aneks zmienia warunki, wybierz dokument przy kredycie. Uzupełnij
          budżet, bufor i wydatki.
        </p>
      )}
    </section>
  );
}
