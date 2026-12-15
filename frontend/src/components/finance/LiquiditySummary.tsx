import type {
  CashflowForecast,
  CashflowShortfall,
} from "../../api/financeTypes";
import { hasPaydayExclusions } from "../../lib/cashflowForecast";
import { formatCalendarDate } from "../../lib/date";
import { formatPLN } from "../../lib/format";

export function ShortfallText({ value }: { value: CashflowShortfall }) {
  return (
    <>
      {value.at_opening ? "Niedobór na otwarciu" : "Pierwszy niedobór"} ·{" "}
      {formatCalendarDate(value.date)} · brakuje {formatPLN(value.missing_pln)}{" "}
      PLN
    </>
  );
}

export function LiquiditySummary({
  forecast,
  compact = false,
}: {
  forecast: CashflowForecast;
  compact?: boolean;
}) {
  const available = forecast.available_today_pln;
  const gap = forecast.first_shortfall;
  const showGap = gap && (!compact || gap.date < forecast.next_payday);
  const known =
    available != null &&
    !hasPaydayExclusions(forecast) &&
    forecast.projected_balance_before_next_payday_pln != null;
  if (available === undefined && !gap) return null;
  return (
    <div
      className={
        compact
          ? "mt-3 text-sm"
          : "mt-4 rounded-lg border border-gray-700 p-3 text-sm"
      }
    >
      <p>
        Jednorazowo dziś{" "}
        <strong className="ml-1 tabular-nums [overflow-wrap:anywhere]">
          {known ? formatPLN(available) + " PLN" : "Brak pełnych danych"}
        </strong>
      </p>
      {known && (
        <p
          className={compact ? "finance-caption" : "mt-1 text-xs text-gray-400"}
        >
          To kwota do wykorzystania dziś zamiast wydatków dziennych do wypłaty.
          Nie sumuj obu limitów.
        </p>
      )}
      {showGap && (
        <p
          className={
            compact ? "mt-2 font-medium" : "mt-2 font-medium text-red-400"
          }
        >
          <ShortfallText value={gap} />
        </p>
      )}
    </div>
  );
}
