import { PayoffProgress, SavePlan } from "./PayoffProgress";
import type { PlanSave } from "../../../api/payoffProgress";
import { isAxiosError } from "axios";
import { PreparationReview } from "./PreparationReview";
import { TermFields } from "./TermFields";
import { useEffect, useRef, useState, type FormEvent } from "react";
import type { LoanDetail } from "../../../api/loans";
import { parsePlnToGrosze } from "../../../api/financeHelpers";
import {
  previewStrategies,
  previewMonthly,
  preparePlan,
  type Preparation,
  type MonthlyPlan,
  type Strategies,
  type Debt,
} from "../../../api/repaymentStrategy";
import { localTodayIso, formatCalendarDate } from "../../../lib/date";
import { MonthlyResults } from "./MonthlyResults";
import { StrategyResults } from "./StrategyResults";

type Row = { id: number; source: string };
const initial: Row[] = [
  { id: 1, source: "" },
  { id: 2, source: "" },
];

function sources(loans: LoanDetail[], month: string) {
  return loans.flatMap((loan) =>
    loan.is_active &&
    loan.active_schedule_revision_id &&
    loan.currency === "PLN"
      ? (loan.overpayment_options ?? [])
          .filter((opt) => opt.due_date.slice(0, 7) === month)
          .map((opt) => ({
            key: JSON.stringify([
              loan.id,
              loan.active_schedule_revision_id,
              opt.bank_number,
              opt.principal_pln,
              opt.months,
              opt.due_date,
            ]),
            id: loan.id,
            revision: loan.active_schedule_revision_id!,
            name: loan.name,
            option: opt,
          }))
      : [],
  );
}

function preparedSources(draft: Preparation) {
  return draft.loans.flatMap(({ id, name, revision, option }) =>
    revision && option
      ? [
          {
            key: JSON.stringify([id, revision, option]),
            id,
            name,
            revision,
            option,
          },
        ]
      : [],
  );
}

export function StrategyPreview({ loans }: { loans: LoanDetail[] }) {
  const [tracking, setTracking] = useState(false);
  const [draft, setDraft] = useState<Preparation | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [expired, setExpired] = useState(false);
  const automatic = !!draft?.token;
  const [resetKey, setResetKey] = useState(0);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  function reset() {
    request.current?.abort();
    setError("");
    setPreparing(false);
    setDraft(null);
    setExpired(false);
    setResetKey((key) => key + 1);
  }
  async function prepare() {
    setError("");
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setPreparing(true);
    if (automatic) setExpired(true);
    try {
      const data = await preparePlan(controller.signal);
      if (controller.signal.aborted) return;
      setDraft(data);
      setExpired(false);
      setResetKey((key) => key + 1);
    } catch {
      if (!controller.signal.aborted)
        setError("Nie udało się przygotować planu. Spróbuj ponownie.");
    } finally {
      if (!controller.signal.aborted) setPreparing(false);
    }
  }
  return (
    <>
      <details className="card mt-4">
        <summary className="cursor-pointer font-semibold">
          Porównaj strategie spłaty
        </summary>
        <p className="my-3 text-sm">
          Lawina kieruje nadwyżkę na najwyższe oprocentowanie, a śnieżna kula na
          najmniejszy pozostały kapitał. Porównaj je ze spłatą bez nadpłat.
        </p>
        <button
          type="button"
          className="btn-primary"
          disabled={preparing}
          onClick={prepare}
        >
          {preparing ? "Sprawdzanie rat…" : "Przygotuj mój plan spłaty"}
        </button>
        {draft && (
          <button className="btn-secondary ml-2" type="button" onClick={reset}>
            Wróć do trybu ręcznego
          </button>
        )}
        {!draft && (
          <p className="my-2 text-sm">
            Gotowy plan zastąpi wpisy w formularzu. Symulacja nie zapisuje zmian
            ani nie zleca płatności.
          </p>
        )}
        {draft && !expired && <PreparationReview draft={draft} />}
        {expired && !preparing && (
          <p role="alert">
            Dane planu uległy zmianie lub wymagają odświeżenia. Przygotuj plan
            ponownie.
          </p>
        )}
        {error && <p role="alert">{error}</p>}
        {(!draft || automatic) && !expired && (
          <StrategyForm
            key={resetKey}
            loans={loans}
            draft={draft}
            reset={reset}
            onSaved={() => setTracking(true)}
            onExpired={() => setExpired(true)}
            preparing={preparing}
          />
        )}
      </details>
      <PayoffProgress
        loans={loans}
        open={tracking}
        toggle={() => setTracking((value) => !value)}
      />
    </>
  );
}

function StrategyForm({
  loans,
  draft,
  reset,
  onSaved,
  onExpired,
  preparing,
}: {
  loans: LoanDetail[];
  draft: Preparation | null;
  reset: () => void;
  onSaved: () => void;
  onExpired: () => void;
  preparing: boolean;
}) {
  const automatic = !!draft;
  const [monthly, setMonthly] = useState(automatic);
  const confirmation = useRef<HTMLInputElement>(null);
  const [month, setMonth] = useState(
    () => draft?.today.slice(0, 7) ?? localTodayIso().slice(0, 7),
  );
  const [rows, setRows] = useState(() =>
    draft
      ? preparedSources(draft).map((s, i) => ({ id: i + 1, source: s.key }))
      : initial,
  );
  const next = useRef(3);

  const request = useRef<AbortController | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{
    plans: Strategies | null;
    monthlyPlan?: MonthlyPlan;
    save?: PlanSave;
    names: string[];
  } | null>(null);
  const available = draft?.token
    ? preparedSources(draft)
    : sources(loans, month);
  const selected = rows.map((row) =>
    available.find((s) => s.key === row.source),
  );
  const stale = rows.some((row, i) => row.source && !selected[i]);
  useEffect(() => () => request.current?.abort(), []);
  function clear(resetConfirmation = true) {
    if (resetConfirmation && confirmation.current)
      confirmation.current.checked = false;
    request.current?.abort();
    setPending(false);

    setError("");
    setResult(null);
  }
  useEffect(() => {
    if (stale) clear();
  }, [stale]);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (preparing) return;

    clear(false);
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "").trim();
    const budget = parsePlnToGrosze(read("budget"), true);
    if (budget === null || !/^\d{4}-(0[1-9]|1[0-2])$/.test(month))
      return setError("Sprawdź miesiąc i budżet.");
    const reserve = parsePlnToGrosze(read("reserve"), true);
    if (read("reserve") && reserve === null)
      return setError("Sprawdź kwotę bufora.");
    const ids = selected.flatMap((s) => (s ? [s.id] : []));
    if (new Set(ids).size !== ids.length)
      return setError("Każdy kredyt z harmonogramu wybierz tylko raz.");
    const debts: Debt[] = [];
    const names: string[] = [];
    for (const [i, row] of rows.entries()) {
      const source = selected[i];
      if (row.source && !source)
        return setError("Wybierz aktualny harmonogram.");
      const get = (field: string) => read(field + row.id);
      const principal =
        source?.option.principal_pln ?? parsePlnToGrosze(get("principal"));
      const months = source?.option.months ?? Number(get("months"));
      const rate_bps = parsePlnToGrosze(get("rate"), true);
      const fee = parsePlnToGrosze(get("fee"), true);
      if (
        !principal ||
        !Number.isSafeInteger(months) ||
        months < 1 ||
        rate_bps === null ||
        fee === null
      )
        return setError(
          "Sprawdź kwoty, liczbę rat i oprocentowanie w pozycji " +
            (i + 1) +
            ".",
        );
      debts.push({ principal, months, rate_bps, fee });
      names.push(source?.name || get("name") || "Kredyt " + (i + 1));
    }
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    try {
      const input = { start_month: month, budget, loans: debts };
      if (monthly) {
        const expenses = parsePlnToGrosze(read("monthly_expenses"), true);
        if (expenses === null || reserve === null || !read("confirmed"))
          return setError("Sprawdź bufor, wydatki i potwierdzenie.");
        const scenario = {
          ...input,
          reserve,
          monthly_expenses: expenses,
          confirmed: true,
          preparation: draft?.token ?? undefined,
        };
        const monthlyPlan = await previewMonthly(scenario, controller.signal);
        if (!controller.signal.aborted) {
          const save =
            draft?.token && monthlyPlan.preview_key
              ? {
                  request_id: crypto.randomUUID(),
                  preview_key: monthlyPlan.preview_key,
                  scenario,
                }
              : undefined;
          setResult({ plans: monthlyPlan.plans, monthlyPlan, names, save });
        }
      } else {
        const plans = await previewStrategies(
          { ...input, ...(reserve === null ? {} : { reserve }) },
          controller.signal,
        );
        if (!controller.signal.aborted) setResult({ plans, names });
      }
    } catch (reason) {
      if (
        !controller.signal.aborted &&
        automatic &&
        isAxiosError(reason) &&
        reason.response?.status === 409
      ) {
        onExpired();
        return;
      }
      if (!controller.signal.aborted)
        setError(
          "Nie udało się porównać strategii. Sprawdź kwoty, okresy i liczbę umów.",
        );
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }
  return (
    <>
      <form
        onReset={reset}
        onSubmit={submit}
        onChange={(event) => clear(event.target !== confirmation.current)}
        autoComplete="off"
        className="space-y-4 text-sm"
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label>
            Miesiąc ostatniej opłaconej raty
            <input
              type="month"
              readOnly={automatic}
              required
              className="input mt-1 w-full"
              value={month}
              onChange={(e) => {
                setMonth(e.target.value);
                setRows(rows.map((r) => ({ ...r, source: "" })));
              }}
            />
          </label>
          <label>
            Budżet miesięczny na wszystkie raty i nadpłaty (zł)
            <input
              className="input mt-1 w-full"
              required
              inputMode="decimal"
              name="budget"
            />
          </label>
        </div>
        {!automatic && (
          <>
            <p>
              Wybierz wspólny miesiąc po opłaceniu rat. Symulacja zaczyna się w
              kolejnym miesiącu.
            </p>
            <button
              type="button"
              className={monthly ? "btn-primary" : "btn-secondary"}
              aria-pressed={monthly}
              onClick={() => {
                clear();
                setMonthly(!monthly);
              }}
            >
              Planuj nadpłaty z prognozą
            </button>
          </>
        )}
        <label className="block">
          Bufor przy odkładaniu na nadpłaty{" "}
          {monthly ? "(zł)" : "(zł, opcjonalnie)"}
          <input
            name="reserve"
            required={monthly}
            className="input mt-1 block w-full sm:max-w-xs"
            inputMode="decimal"
          />
        </label>
        {monthly ? (
          <>
            <label className="block">
              Miesięczne wydatki poza prognozą (zł)
              <input
                required
                name="monthly_expenses"
                inputMode="decimal"
                className="input mt-1 block w-full sm:max-w-xs"
              />
            </label>
            <p>
              Po opłaceniu rat za bieżący miesiąc odłożymy w symulacji tę kwotę
              na każdy miesiąc prognozy, także na resztę bieżącego i ostatni
              niepełny miesiąc. Wpisz 0, jeśli prognoza zawiera wszystkie
              wydatki.
            </p>
            <p>
              Sprawdzimy salda kont budżetowych na początku i końcu każdego
              dnia. Kwotę na nadpłaty rezerwujemy od pierwszego dnia każdego
              kolejnego pełnego miesiąca. Symulacja nie zleca płatności.
            </p>
          </>
        ) : (
          <p>
            Wpisz bufor lub 0, aby sprawdzić, czy możesz dziś odłożyć nadpłaty z
            pierwszego miesiąca wraz z prowizjami. Prognoza obejmuje konta
            budżetowe do najbliższej wypłaty. Puste pole pomija odczyt budżetu.
          </p>
        )}
        {rows.map(({ id, source }, i) => {
          const current = selected[i];
          return (
            <fieldset
              key={id}
              className="min-w-0 rounded-xl border border-gray-600 p-3"
            >
              <legend className="px-1 font-semibold">Kredyt {i + 1}</legend>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <label className="min-w-0 sm:col-span-2">
                  Źródło kapitału
                  <select
                    disabled={automatic}
                    value={source}
                    className="input mt-1 w-full"
                    onChange={(e) =>
                      setRows(
                        rows.map((row) =>
                          row.id === id ? { id, source: e.target.value } : row,
                        ),
                      )
                    }
                  >
                    <option value="">Wpisuję ręcznie</option>
                    {source && !current && (
                      <option value={source} disabled>
                        Plan niedostępny
                      </option>
                    )}
                    {available.map((s) => (
                      <option
                        key={s.key}
                        value={s.key}
                        disabled={selected.some(
                          (other, j) => j !== i && other?.id === s.id,
                        )}
                      >
                        {s.name} · po racie{" "}
                        {formatCalendarDate(s.option.due_date)}
                      </option>
                    ))}
                  </select>
                </label>
                {!current && (
                  <label className="sm:col-span-2">
                    Nazwa (opcjonalnie)
                    <input name={"name" + id} className="input mt-1 w-full" />
                  </label>
                )}
                <label>
                  Kapitał po racie (zł)
                  <input
                    key={"p" + source}
                    name={"principal" + id}
                    required
                    inputMode="decimal"
                    readOnly={!!current}
                    defaultValue={
                      current
                        ? (current.option.principal_pln / 100).toFixed(2)
                        : ""
                    }
                    className="input mt-1 w-full"
                  />
                </label>
                <label>
                  Pozostałe raty
                  <input
                    key={"m" + source}
                    name={"months" + id}
                    required
                    type="number"
                    min={1}
                    readOnly={!!current}
                    defaultValue={current?.option.months}
                    className="input mt-1 w-full"
                  />
                </label>
                <TermFields
                  key={source}
                  source={current}
                  automatic={automatic}
                  suffix={String(id)}
                />
              </div>
              {!automatic && rows.length > 2 && (
                <button
                  type="button"
                  className="btn-secondary mt-3"
                  onClick={() => {
                    clear();
                    setRows(rows.filter((r) => r.id !== id));
                  }}
                >
                  Usuń kredyt {i + 1}
                </button>
              )}
            </fieldset>
          );
        })}
        {!automatic && (
          <button
            className="btn-secondary"
            type="button"
            onClick={() => {
              clear();
              setRows([...rows, { id: next.current++, source: "" }]);
            }}
          >
            Dodaj kredyt
          </button>
        )}
        <p>
          Równe raty w PLN, stała stopa, miesiące 30/360. Po wymaganych ratach
          nadpłata skraca okres. Prowizja jest stała za każdą nadpłatę. Gdy
          nadwyżka nie przekracza prowizji wybranego kredytu, pozostaje
          niewykorzystana. Nie przenosimy jej na kolejny miesiąc. Przy remisie
          decyduje kolejność na liście. Dane służą tylko do obliczeń.
        </p>
        {!automatic && selected.some(Boolean) && (
          <label key={JSON.stringify(rows)} className="block">
            <input type="checkbox" required /> Potwierdzam terminową spłatę do
            wskazanych rat w harmonogramach i sprawdzenie stóp oraz prowizji.
          </label>
        )}
        {monthly && (
          <label className="block">
            <input
              ref={confirmation}
              type="checkbox"
              name="confirmed"
              required
            />{" "}
            Potwierdzam kapitały, stopy, prowizje i spłatę rat za bieżący
            miesiąc. Potwierdzam też prognozowane wpływy i wydatki. Prognoza
            zawiera wszystkie przyszłe raty w jej okresie, każdą dokładnie raz.
          </label>
        )}
        {stale && (
          <p role="alert">Harmonogram się zmienił. Wybierz źródło ponownie.</p>
        )}

        {error && <p role="alert">{error}</p>}
        <button
          type="submit"
          className="btn-primary"
          disabled={pending || stale || preparing}
        >
          {pending ? "Obliczanie…" : "Porównaj spłaty"}
        </button>
        <button type="reset" className="btn-secondary ml-2">
          Wyczyść porównanie
        </button>
      </form>
      <div aria-live="polite">
        {!stale && result?.monthlyPlan && (
          <MonthlyResults plan={result.monthlyPlan} names={result.names} />
        )}
        {!stale && result?.save && (
          <SavePlan
            key={result.save.request_id}
            input={result.save}
            onSaved={onSaved}
          />
        )}
        {!stale && result?.plans && (
          <StrategyResults plans={result.plans} names={result.names} />
        )}
      </div>
    </>
  );
}
