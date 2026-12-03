import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import api from "../../lib/api";
import { localTodayIso } from "../../lib/date";
import { formatPLN } from "../../lib/format";
import { parseSignedMinor } from "../../lib/openingBalances";
import type { Scenario } from "../../api/advisorDecisions";

type Currency = "PLN" | "EUR" | "USD";
type Quote = { rate: string; effective_date: string; source: string };
type Result = Scenario & { installments_outside_forecast: number };

export function FinanceScenario() {
  const [date, setDate] = useState(localTodayIso);
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState<Currency>("PLN");
  const [rate, setRate] = useState("");
  const [fee, setFee] = useState("");
  const [installments, setInstallments] = useState("1");
  const quote = useQuery({
    queryKey: ["finance", "scenario-reference-rate", currency],
    queryFn: async () =>
      (await api.get<Quote>(`/finance/cashflow/reference-rate/${currency}`))
        .data,
    enabled: currency !== "PLN",
    retry: false,
  });
  const scenario = useMutation({
    mutationFn: async (input: {
      expense_date: string;
      amount_minor: number;
      currency: Currency;
      installments: number;
      fx_rate: string;
      fee_pln_minor: number;
    }) => (await api.post<Result>("/finance/cashflow/scenario", input)).data,
  });
  const amountMinor = parseSignedMinor(amount);
  const feeMinor = parseSignedMinor(fee);
  const count = Number(installments);
  const normalizedRate =
    currency === "PLN" ? "1" : rate.trim().replace(",", ".");
  const validRate =
    /^\d+(?:\.\d{1,6})?$/.test(normalizedRate) &&
    Number(normalizedRate) > 0 &&
    Number(normalizedRate) < 1_000_000;
  const valid =
    date &&
    amountMinor !== null &&
    amountMinor > 0 &&
    feeMinor !== null &&
    feeMinor >= 0 &&
    Number.isInteger(count) &&
    count >= 1 &&
    count <= 120 &&
    validRate;
  const result = scenario.data;
  return (
    <details className="card mb-6">
      <summary className="cursor-pointer text-lg font-semibold">
        Symulator wydatku i rat
      </summary>
      <p className="mt-2 text-sm text-gray-400">
        Szacunek nie zapisuje transakcji w księdze. Prowizję doliczamy do
        pierwszej raty.
      </p>
      <form
        className="mt-4 flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (!valid || amountMinor === null || feeMinor === null) return;
          scenario.mutate({
            expense_date: date,
            amount_minor: amountMinor,
            currency,
            installments: count,
            fx_rate: normalizedRate,
            fee_pln_minor: feeMinor,
          });
        }}
        onChange={() => scenario.reset()}
      >
        <label className="grid gap-1 text-sm">
          Data pierwszej raty
          <input
            className="input"
            type="date"
            required
            value={date}
            onChange={(event) => setDate(event.target.value)}
          />
        </label>
        <label className="grid gap-1 text-sm">
          Kwota
          <input
            className="input"
            inputMode="decimal"
            required
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
          />
        </label>
        <label className="grid gap-1 text-sm">
          Waluta
          <select
            className="input"
            value={currency}
            onChange={(event) => {
              setCurrency(event.target.value as Currency);
              setRate("");
            }}
          >
            <option>PLN</option>
            <option>EUR</option>
            <option>USD</option>
          </select>
        </label>
        <label className="grid gap-1 text-sm">
          Liczba rat
          <input
            className="input w-24"
            type="number"
            min="1"
            max="120"
            step="1"
            value={installments}
            onChange={(event) => setInstallments(event.target.value)}
          />
        </label>
        <label className="grid gap-1 text-sm">
          Prowizja (PLN)
          <input
            className="input"
            inputMode="decimal"
            value={fee}
            onChange={(event) => setFee(event.target.value)}
          />
        </label>
        {currency !== "PLN" && (
          <label className="grid gap-1 text-sm">
            Kurs {currency}/PLN
            <input
              className="input"
              inputMode="decimal"
              required
              value={rate}
              onChange={(event) => setRate(event.target.value)}
            />
          </label>
        )}
        <button
          className="btn-primary"
          type="submit"
          disabled={!valid || scenario.isPending}
        >
          Oblicz wariant
        </button>
      </form>
      {currency !== "PLN" && (
        <div className="mt-3 text-sm text-gray-400">
          {quote.isLoading ? (
            "Pobieranie kursu NBP…"
          ) : quote.data ? (
            <p>
              Kurs referencyjny NBP: {quote.data.rate} PLN, z dnia{" "}
              {quote.data.effective_date}.{" "}
              <button
                type="button"
                className="underline"
                onClick={() => {
                  setRate(quote.data.rate);
                  scenario.reset();
                }}
              >
                Użyj kursu
              </button>
            </p>
          ) : (
            "Kurs NBP niedostępny — wpisz własny."
          )}
        </div>
      )}
      {scenario.isPending && <p role="status">Obliczam…</p>}
      {scenario.isError && (
        <p role="alert" className="mt-3 text-red-400">
          Nie udało się obliczyć wariantu. Sprawdź datę i kwoty.
        </p>
      )}
      {result && (
        <div className="mt-4 space-y-1 text-sm" role="status">
          <p>
            Najniższe saldo bez wariantu:{" "}
            {formatPLN(result.baseline_minimum.projected_balance_pln)} PLN (
            {result.baseline_minimum.date}).
          </p>
          <p>
            Najniższe saldo z wariantem:{" "}
            {formatPLN(result.scenario_minimum.projected_balance_pln)} PLN (
            {result.scenario_minimum.date}).
          </p>
          <p>
            {result.first_negative_date
              ? `Pierwsze ujemne saldo na koniec dnia: ${result.first_negative_date}.`
              : "Brak ujemnego salda na koniec dnia w dostępnym okresie."}
          </p>
          {result.opening_balance_negative && (
            <p>Saldo otwarcia jest już ujemne.</p>
          )}
          {result.installments_outside_forecast > 0 && (
            <p>
              Poza horyzontem prognozy pozostaje rat:{" "}
              {result.installments_outside_forecast}.
            </p>
          )}
          {result.excluded_obligation_reasons.length > 0 && (
            <p>Prognoza pomija część zobowiązań.</p>
          )}
          {!result.covers_day_before_payday && (
            <p>Prognoza nie obejmuje dnia przed wypłatą.</p>
          )}
          <p className="text-gray-400">
            Zakres: {result.forecast_start} – {result.forecast_end}. Wynik nie
            gwarantuje płynności.
          </p>
        </div>
      )}
    </details>
  );
}
