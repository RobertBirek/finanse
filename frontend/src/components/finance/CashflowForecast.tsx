import { CashflowComparison } from "./CashflowComparison";
import { LiquiditySummary } from "./LiquiditySummary";
import { ForecastInstallments } from "./ForecastInstallments";
import {
  budgetProgress,
  type CashflowForecast as CashflowForecastData,
} from "../../api/finance";
import { formatPLN } from "../../lib/format";
import { formatCalendarDate } from "../../lib/date";
import {
  forecastExclusionLabel,
  hasPaydayExclusions,
} from "../../lib/cashflowForecast";
import { CashflowMetric } from "./SummaryCard";

type CashflowForecastProps = {
  forecast?: CashflowForecastData;
  loading: boolean;
  error: boolean;
  onRetry?: () => void;
};

export function CashflowForecast({
  forecast,
  loading,
  error,
  onRetry,
}: CashflowForecastProps) {
  if (loading) {
    return (
      <div className="mb-6 flex justify-center py-8">
        <div className="h-6 w-6 animate-spin rounded-full border-2 border-advisor-500 border-t-transparent" />
      </div>
    );
  }

  if (error) {
    return (
      <p className="card mb-6 text-sm text-red-400">
        Nie udało się pobrać prognozy płynności.
        {onRetry && (
          <button type="button" className="ml-2 underline" onClick={onRetry}>
            Spróbuj ponownie
          </button>
        )}
      </p>
    );
  }

  if (!forecast) {
    return (
      <p className="card mb-6 text-sm text-gray-500">
        Brak prognozy płynności.
      </p>
    );
  }

  const budget = forecast.budgets;
  const balanceBeforePayday = forecast.projected_balance_before_next_payday_pln;
  const shortHorizon = balanceBeforePayday == null;
  const omissions = hasPaydayExclusions(forecast);
  const lowest = forecast.lowest_balance_before_payday;
  const budgetProgressInfo = budgetProgress(
    budget.total_budget_pln,
    budget.total_spent_pln,
  );

  return (
    <section className="card mb-6 border border-advisor-500/30 bg-linear-to-br/srgb from-advisor-500/10 via-gray-900 to-gray-900">
      <div className="mb-6 flex flex-col gap-1 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-advisor-300">
            Płynność
          </p>
          <h2 className="text-lg font-semibold text-white">
            Prognoza do wypłaty
          </h2>
        </div>
        <p className="text-xs text-gray-400">Prognoza, bez księgowania</p>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
        <CashflowMetric
          label={
            omissions && !shortHorizon
              ? "Szacunek przed wypłatą"
              : "Przed wypłatą"
          }
          amount={balanceBeforePayday}
          detail={
            shortHorizon
              ? "Horyzont nie obejmuje całego okresu do wypłaty."
              : undefined
          }
        />
        <CashflowMetric
          label={
            shortHorizon
              ? "Najniższe saldo w dostępnym okresie"
              : lowest
                ? "Najniższe saldo do wypłaty"
                : "Najniższe saldo"
          }
          amount={lowest?.projected_balance_pln ?? forecast.lowest_balance_pln}
          detail={lowest && formatCalendarDate(lowest.date)}
        />
        {omissions ? (
          <div>
            <p className="text-xs text-amber-300">Limit dzienny niepewny</p>
            <p className="mt-1 text-sm text-amber-200">
              Prognoza nie obejmuje wszystkich zobowiązań.
            </p>
          </div>
        ) : (
          <CashflowMetric
            label="Bezpiecznie dziennie"
            amount={forecast.safe_daily_limit_pln}
            neutral
          />
        )}
        <div>
          <p className="text-xs text-gray-400">Następna wypłata</p>
          <p className="mt-1 text-xl font-bold text-white">
            {formatCalendarDate(forecast.next_payday)}
          </p>
        </div>
      </div>
      <LiquiditySummary forecast={forecast} />
      <ForecastInstallments forecast={forecast} />
      {forecast.has_excluded_obligations ? (
        <p className="mt-3 text-xs text-amber-300">
          Pominięte pozycje:{" "}
          {forecast.excluded_obligation_reasons
            ?.map(forecastExclusionLabel)
            .join(", ") || "brak pełnych danych"}
          .
        </p>
      ) : null}
      <CashflowComparison />
      <div className="mt-6 border-t border-gray-800 pt-4">
        <h3 className="mb-3 text-sm font-medium text-gray-400">
          Budżety w tym miesiącu
        </h3>
        {forecast.budgets.total_budget_pln === 0 ? (
          <p className="text-sm text-gray-500">Brak budżetów w tym miesiącu</p>
        ) : (
          <div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <div>
                <p className="text-xs text-gray-400">Limit</p>
                <p className="mt-1 font-mono text-sm text-white">
                  {formatPLN(budget.total_budget_pln)} PLN
                </p>
              </div>
              <div>
                <p className="text-xs text-gray-400">Wydano</p>
                <p className="mt-1 font-mono text-sm text-white">
                  {formatPLN(budget.total_spent_pln)} PLN
                </p>
              </div>
              <div>
                <p className="text-xs text-gray-400">Pozostało</p>
                <p className="mt-1 font-mono text-sm text-white">
                  {formatPLN(budget.remaining_pln)} PLN
                </p>
              </div>
            </div>
            <div
              role="progressbar"
              aria-label="Wykorzystanie budżetu"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={budgetProgressInfo.percent}
              className="mt-3 h-2 w-full overflow-hidden rounded-full bg-gray-800"
            >
              <div
                className={`h-full rounded-full ${budgetProgressInfo.over ? "bg-red-500" : "bg-advisor-500"}`}
                style={{ width: `${budgetProgressInfo.percent}%` }}
              />
            </div>
            {balanceBeforePayday !== null &&
              budget.remaining_pln > balanceBeforePayday && (
                <p className="mt-2 text-xs text-amber-400">
                  Budżety przekraczają prognozowaną płynność o{" "}
                  {formatPLN(budget.remaining_pln - balanceBeforePayday)} PLN
                </p>
              )}
          </div>
        )}
      </div>
      <div className="mt-6 border-t border-gray-800 pt-4">
        <h3 className="mb-3 text-sm font-medium text-gray-400">
          Salda dzienne
        </h3>
        <ul className="space-y-1">
          {forecast.days.map((day) => (
            <li
              key={day.date}
              className="flex items-center justify-between text-sm"
            >
              <span className="text-gray-300">
                {formatCalendarDate(day.date)}
              </span>
              <span
                className={`font-mono ${day.projected_balance_pln >= 0 ? "text-green-400" : "text-red-400"}`}
              >
                {formatPLN(day.projected_balance_pln)} PLN
              </span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
