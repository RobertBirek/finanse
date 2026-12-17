import { TermFields, type ScheduleSource } from "./TermFields";
import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  previewOverpayment,
  type Comparison,
  type Scenario,
} from "../../../api/overpayment";
import type { LoanDetail, OverpaymentOption } from "../../../api/loans";
import { parsePlnToGrosze } from "../../../api/financeHelpers";
import { LiquidityResult } from "./LiquidityResult";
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

export function OverpaymentPreview({ loan }: { loan?: LoanDetail }) {
  const [choice, setChoice] = useState("");
  const options =
    loan?.is_active && loan.active_schedule_revision_id
      ? (loan.overpayment_options ?? [])
      : [];
  const choices = options.map((option) => ({
    option,
    key: [
      loan?.id,
      loan?.active_schedule_revision_id,
      option.bank_number,
      option.due_date,
      option.principal_pln,
      option.months,
    ].join("/"),
  }));
  const selected = choices.find((item) => item.key === choice);
  useEffect(() => {
    if (choice && !selected) setChoice("");
  }, [choice, selected]);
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

      {loan && choices.length > 0 ? (
        <label className="block text-sm">
          Źródło danych · {loan.name}
          <select
            className="input mt-1 w-full"
            value={selected?.key ?? ""}
            onChange={(event) => setChoice(event.target.value)}
          >
            <option value="">Wpiszę dane samodzielnie</option>
            {choices.map(({ key, option }) => (
              <option key={key} value={key}>
                Po racie {option.bank_number} ·{" "}
                {formatCalendarDate(option.due_date)}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <p className="mb-3 text-sm">
          {loan
            ? "Brak spójnego planu przyszłych rat z saldem po spłacie. Wpisz dane ręcznie."
            : "Aby skorzystać z planu bankowego, wybierz aktywną umowę z harmonogramem."}
        </p>
      )}
      {choices.length > 0 && (
        <p className="my-2 text-sm">
          Zmiana źródła wyczyści formularz. Oprocentowanie i prowizję sprawdź w
          banku.
        </p>
      )}
      <PreviewForm
        loanId={loan?.id}
        key={selected?.key ?? "manual"}
        option={selected?.option}
        source={
          selected && loan?.active_schedule_revision_id
            ? { id: loan.id, revision: loan.active_schedule_revision_id }
            : undefined
        }
        onReset={() => setChoice("")}
      />
    </details>
  );
}

function PreviewForm({
  loanId,
  option,
  source,
  onReset,
}: {
  loanId?: string;
  option?: OverpaymentOption;
  source?: ScheduleSource;
  onReset: () => void;
}) {
  const [result, setResult] = useState<Comparison>();
  const [resetKey, setResetKey] = useState(0);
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
    const reserve = parsePlnToGrosze(read("reserve"), true);
    if (read("reserve") && reserve === null) {
      setError(
        "Podaj bufor w złotych, z dokładnością do grosza, lub pozostaw pole puste.",
      );
      return;
    }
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
          ...(reserve === null ? {} : { reserve }),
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
    <>
      <form
        autoComplete="off"
        onSubmit={calculate}
        onChange={clear}
        onReset={() => {
          clear();
          setResetKey((value) => value + 1);
          onReset();
        }}
      >
        <div className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
          <label>
            Dzień nadpłaty
            <input
              required
              name="date"
              defaultValue={option?.due_date}
              readOnly={!!option}
              type="date"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Pozostały kapitał (zł)
            <input
              required
              name="principal"
              defaultValue={
                option
                  ? (BigInt(option.principal_pln) / 100n).toString() +
                    "," +
                    String(option.principal_pln % 100).padStart(2, "0")
                  : ""
              }
              readOnly={!!option}
              inputMode="decimal"
              className="input mt-1 w-full"
            />
          </label>
          <label>
            Pozostałe raty
            <input
              required
              name="months"
              defaultValue={option?.months}
              readOnly={!!option}
              type="number"
              min="1"
              className="input mt-1 w-full"
            />
          </label>
          <TermFields loanId={loanId} key={resetKey} source={source} />
          <label>
            Nadpłata (zł)
            <input
              required
              name="extra"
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
        <div className="my-4 rounded-xl border border-gray-600 p-3 text-sm">
          <label className="block font-semibold">
            Bufor do wypłaty (zł, opcjonalnie)
            <input
              name="reserve"
              inputMode="decimal"
              aria-describedby="reserve-help"
              className="input mt-1 w-full sm:max-w-xs block"
            />
          </label>
          <p id="reserve-help" className="mt-2">
            Wpisz kwotę, którą chcesz zachować, aby sprawdzić nadpłatę w
            prognozie. Wpisz 0, jeśli nie potrzebujesz bufora. Puste pole pomija
            sprawdzanie płynności.
          </p>
        </div>
        {option && (
          <label className="my-3 flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" required />
            Przyjmuję planowany kapitał po racie {option.bank_number} i zakładam
            terminową spłatę wszystkich rat do tego dnia. To wartość z
            harmonogramu. Potwierdzam sprawdzenie stopy i prowizji.
          </label>
        )}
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
            {result.liquidity && <LiquidityResult value={result.liquidity} />}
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
    </>
  );
}
