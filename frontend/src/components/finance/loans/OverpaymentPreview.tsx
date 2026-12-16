import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  previewOverpayment,
  type Comparison,
  type Scenario,
} from "../../../api/overpayment";
import { parsePlnToGrosze } from "../../../api/financeHelpers";
import { formatPLN } from "../../../lib/format";
import { formatCalendarDate } from "../../../lib/date";

function Variant({
  title,
  plan,
  baseline = false,
}: {
  title: string;
  plan: Scenario;
  baseline?: boolean;
}) {
  const money = (amount: number) => formatPLN(amount) + " zł";
  const rows = [
    ["Liczba rat", plan.months],
    ["Pierwsza rata", money(plan.first)],
    ...(plan.after_change === null
      ? []
      : [["Po zmianie stopy", money(plan.after_change)]]),
    ["Ostatnia rata", money(plan.last)],
    ["Odsetki", money(plan.interest)],
    ["Łącznie do zapłaty", money(plan.total)],
  ];
  return (
    <div className="min-w-0 rounded-xl border border-gray-600 p-3">
      <h3 className="font-semibold">{title}</h3>
      {!baseline && (
        <p className="my-2 font-semibold">
          {plan.savings < 0 ? "Dodatkowy koszt" : "Oszczędność"}{" "}
          {money(Math.abs(plan.savings))}
        </p>
      )}
      <dl className="mt-2 text-sm">
        {rows.map(([label, value]) => (
          <div
            key={label}
            className="flex flex-wrap justify-between gap-x-2 py-1"
          >
            <dt>{label}</dt>
            <dd className="tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function OverpaymentPreview() {
  const [result, setResult] = useState<Comparison>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const request = useRef<AbortController>();
  useEffect(() => () => request.current?.abort(), []);
  function clear() {
    request.current?.abort();
    setPending(false);
    setResult(undefined);
    setError("");
  }
  async function calculate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    clear();
    const form = new FormData(event.currentTarget);
    const read = (key: string) => String(form.get(key) ?? "").trim();
    const principal = parsePlnToGrosze(read("principal"));
    const extra = parsePlnToGrosze(read("extra"), true);
    const fee = parsePlnToGrosze(read("fee"), true);
    const rate = parsePlnToGrosze(read("rate"), true);
    const months = Number(read("months"));
    const change = read("change") ? Number(read("change")) : null;
    const next = parsePlnToGrosze(read("next"), true);
    if (
      principal === null ||
      extra === null ||
      rate === null ||
      fee === null ||
      (read("next") && next === null)
    ) {
      setError(
        "Podaj dodatni kapitał i nieujemne kwoty oraz stopy do dwóch miejsc po przecinku.",
      );
      return;
    }
    if (extra > principal || (!extra && fee)) {
      setError(
        "Nadpłata nie może przekraczać kapitału. Przy zerowej nadpłacie wpisz zerową prowizję.",
      );
      return;
    }
    if (
      (change === null) !== (next === null) ||
      (change !== null && change >= months)
    ) {
      setError(
        "Podaj oba pola zmiany stopy. Zmiana musi nastąpić przed ostatnią ratą.",
      );
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    try {
      const response = await previewOverpayment(
        {
          as_of: read("date"),
          principal,
          extra,
          fee,
          rate_bps: rate,
          months,
          change_after: change,
          new_rate_bps: next,
        },
        controller.signal,
      );
      if (!controller.signal.aborted) setResult(response);
    } catch {
      if (!controller.signal.aborted)
        setError(
          "Nie udało się obliczyć wariantów. Sprawdź okres, kwoty i stopy lub spróbuj ponownie.",
        );
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }
  return (
    <details className="card mt-4">
      <summary className="cursor-pointer font-semibold">
        Symulator nadpłaty
      </summary>
      <p className="my-3 text-sm">
        Szacunek dla równych rat miesięcznych w PLN (30/360). Wpisz kapitał z
        banku tuż po zapłaceniu raty, bez zaległości. Nadpłata w tym samym dniu
        w całości zmniejsza kapitał. Dane nie zmienią umowy, salda ani prognozy.
      </p>
      <form
        autoComplete="off"
        onSubmit={calculate}
        onChange={clear}
        onReset={clear}
      >
        <div className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
          <label>
            Dzień nadpłaty
            <input
              required
              name="date"
              type="date"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Pozostały kapitał (zł)
            <input
              required
              name="principal"
              inputMode="decimal"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Pozostałe raty
            <input
              required
              name="months"
              type="number"
              min="1"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Oprocentowanie roczne (%)
            <input
              required
              name="rate"
              inputMode="decimal"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Nadpłata (zł)
            <input
              required
              name="extra"
              inputMode="decimal"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Prowizja (zł, wpisz 0 przy braku)
            <input
              required
              name="fee"
              inputMode="decimal"
              className="input mt-1 w-full"
            />
          </label>
        </div>
        <p className="my-3 text-sm">
          Opcjonalnie zmień stopę raz. Puste pola oznaczają stałą stopę przez
          cały okres. Po zmianie przeliczamy ratę do końca okresu ustalonego w
          dniu nadpłaty.
        </p>
        <div className="grid gap-3 text-sm sm:grid-cols-2">
          <label>
            Zmiana po ilu ratach
            <input
              name="change"
              type="number"
              min="1"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Nowa stopa roczna (%)
            <input
              name="next"
              inputMode="decimal"
              className="input mt-1 w-full"
            />
          </label>
        </div>
        <div className="my-3 flex flex-wrap gap-2">
          <button className="btn-primary" disabled={pending}>
            {pending ? "Obliczanie…" : "Porównaj warianty"}
          </button>
          <button type="reset" className="btn-secondary">
            Wyczyść
          </button>
        </div>
      </form>
      {error && <p role="alert">{error}</p>}
      <div aria-live="polite">
        {result && (
          <>
            <h2 className="my-3 font-semibold">
              Symulacja na {formatCalendarDate(result.as_of)}
            </h2>
            <div className="grid gap-3 lg:grid-cols-3">
              <Variant title="Bez nadpłaty" plan={result.baseline} baseline />
              <Variant title="Niższa rata" plan={result.lower} />
              <Variant title="Krótszy okres" plan={result.shorter} />
            </div>
            <p className="mt-3 text-sm">
              Suma obejmuje kapitał, odsetki i podaną prowizję. Pomija
              ewentualny zwrot kosztów. Skrócenie okresu może wymagać dyspozycji
              w banku. Zaokrąglenia i data rozliczenia mogą zmienić wynik.
            </p>
          </>
        )}
      </div>
    </details>
  );
}
