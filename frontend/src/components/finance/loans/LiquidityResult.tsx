import type { Liquidity } from "../../../api/overpayment";
import { formatCalendarDate } from "../../../lib/date";
import { formatPLN } from "../../../lib/format";

const explanations = {
  outside_cycle: "Wybierz dzień od dziś do dnia poprzedzającego wypłatę.",
  excluded:
    "Prognoza pomija część zobowiązań. Sprawdź wydatki i możliwe podwójne raty.",
  incomplete:
    "Prognoza nie obejmuje całego okresu. Sprawdź jej horyzont w ustawieniach.",
  out_of_range: "Kwoty przekraczają obsługiwany zakres.",
};

export function LiquidityResult({ value }: { value: Liquidity }) {
  return (
    <section
      aria-label="Płynność po nadpłacie"
      className="mb-4 rounded-xl border border-gray-600 p-4 text-sm"
    >
      <h3 className="font-semibold">
        Płynność do wypłaty {formatCalendarDate(value.next_payday)}
      </h3>
      {"reason" in value ? (
        <p className="mt-2">
          Nie można wyznaczyć limitu. {explanations[value.reason]}
        </p>
      ) : (
        <>
          <dl className="my-3 grid gap-3 sm:grid-cols-3">
            <div>
              <dt>Limit nadpłaty z buforem</dt>
              <dd className="text-lg font-semibold tabular-nums">
                {formatPLN(value.limit_pln)} zł
              </dd>
            </div>
            <div>
              <dt>
                Najniższe saldo · {formatCalendarDate(value.minimum_date)}
              </dt>
              <dd className="text-lg font-semibold tabular-nums">
                {formatPLN(value.minimum_pln)} zł
              </dd>
            </div>
            <div>
              <dt>Saldo przed wypłatą</dt>
              <dd className="text-lg font-semibold tabular-nums">
                {formatPLN(value.before_payday_pln)} zł
              </dd>
            </div>
          </dl>
          <p className="font-semibold">
            {value.first_breach ? (
              <>
                Pierwszy spadek poniżej bufora{" "}
                {formatCalendarDate(value.first_breach)}. Maksymalnie zabraknie{" "}
                {formatPLN(value.reserve_gap_pln)} zł do utrzymania bufora.
              </>
            ) : (
              "Prognoza zachowuje wybrany bufor."
            )}
          </p>
          <p className="mt-2">
            Uwzględniamy sumę kont budżetowych, obecny plan rat oraz nadpłatę z
            prowizją na początku wybranego dnia. Limit zakłada podaną kwotę
            prowizji. Sprawdź dostępne środki na koncie spłaty i nieplanowane
            wydatki.
          </p>
        </>
      )}
    </section>
  );
}
