import { isAxiosError } from "axios";
import { useState, type FormEvent } from "react";
import { parsePlnToGrosze } from "../../../api/financeHelpers";
import type { LoanDetail } from "../../../api/loans";
import {
  useProgress,
  usePlanUpdate,
  type PlanSave,
  type Goal,
  type Progress,
} from "../../../api/payoffProgress";
import { formatPLN } from "../../../lib/format";

const money = (n: number) => formatPLN(n) + " zł";
const month = (s: string) => s.slice(5, 7) + "." + s.slice(0, 4);
const labels = {
  done: "Cel osiągnięty",
  future: "Zaplanowano",
  partial: "Częściowo",
  open: "Bieżący miesiąc",
  missed: "Po terminie",
};
function problem(error: unknown) {
  if (
    isAxiosError(error) &&
    error.response?.status === 409 &&
    typeof error.response.data?.detail === "string"
  )
    return error.response.data.detail;
  return "Nie potwierdzono zapisu. Sprawdź aktualny stan planu.";
}

export function SavePlan({
  input,
  onSaved,
}: {
  input: PlanSave;
  onSaved: () => void;
}) {
  const save = usePlanUpdate();
  return (
    <div className="my-4 space-y-2 text-sm">
      <p>
        Zapiszesz cele miesięczne i planowane prowizje. Salda i harmonogramy
        pozostaną bez zmian.
      </p>
      <button
        type="button"
        className="btn-primary"
        disabled={save.isPending || save.isSuccess}
        onClick={() => save.mutate(input, { onSuccess: onSaved })}
      >
        {save.isPending
          ? "Zapisywanie…"
          : save.isSuccess
            ? "Zapisano plan"
            : "Zapisz plan do monitorowania"}
      </button>
      {save.isError && <p role="alert">{problem(save.error)}</p>}
    </div>
  );
}

function GoalRow({
  goal,
  plan,
  loan,
}: {
  goal: Goal;
  plan: Progress;
  loan?: LoanDetail;
}) {
  const update = usePlanUpdate();
  const [editing, setEditing] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const regular = loan?.installments.filter(
    (i) => i.due_date.slice(0, 7) === goal.month.slice(0, 7),
  );
  function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const amount = parsePlnToGrosze(
      String(new FormData(event.currentTarget).get("amount") ?? "").trim(),
      true,
    );
    setInvalid(amount === null);
    if (amount !== null)
      update.mutate(
        {
          plan: plan.id,
          version: plan.version,
          target: goal.id,
          confirmed: amount,
        },
        { onSuccess: () => setEditing(false) },
      );
  }
  return (
    <li className="min-w-0 space-y-2 rounded-xl border border-gray-600 p-3 break-words">
      <h4 className="font-semibold">
        {month(goal.month)} · {goal.name}
      </h4>
      <p>
        {labels[goal.status]} · {money(goal.confirmed)} z{" "}
        {money(goal.principal)}
      </p>
      <p>
        {goal.confirmed > goal.principal
          ? "Ponad cel " + money(goal.confirmed - goal.principal)
          : "Do celu " + money(goal.principal - goal.confirmed)}{" "}
        · planowana prowizja {money(goal.fee)}
      </p>
      {!plan.archived &&
        (goal.changed ? (
          <p>
            Harmonogram zmieniono lub umowa jest nieaktywna. Sprawdź plan przed
            kolejną nadpłatą.
          </p>
        ) : regular?.length ? (
          regular.map((r) => (
            <p key={r.id}>
              Rata {r.number} · pokryto {money(r.paid_pln)} z{" "}
              {money(r.total_pln)}
            </p>
          ))
        ) : (
          <p>Brak danych o pokryciu raty.</p>
        ))}
      {!plan.archived &&
        goal.status !== "future" &&
        (editing ? (
          <form onSubmit={confirm} className="space-y-2">
            <label className="block">
              Łączna nadpłata kapitału za ten miesiąc (zł)
              <input
                className="input mt-1 w-full"
                name="amount"
                inputMode="decimal"
                required
                defaultValue={
                  goal.confirmed ? (goal.confirmed / 100).toFixed(2) : ""
                }
              />
            </label>
            <p>
              Wpisz sumę potwierdzoną przez bank, bez raty i prowizji. Nowa
              kwota zastąpi poprzednią. Wpisz 0, aby ją wycofać.
            </p>
            {invalid && <p role="alert">Sprawdź kwotę nadpłaty.</p>}
            <button
              type="submit"
              className="btn-primary"
              disabled={update.isPending}
            >
              Potwierdź kwotę
            </button>
            <button
              type="button"
              className="btn-secondary ml-2"
              disabled={update.isPending}
              onClick={() => setEditing(false)}
            >
              Anuluj
            </button>
          </form>
        ) : (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setEditing(true)}
          >
            {goal.confirmed ? "Skoryguj kwotę" : "Potwierdź nadpłatę"}
          </button>
        ))}
      {update.isError && <p role="alert">{problem(update.error)}</p>}
    </li>
  );
}

function Plan({ plan, loans }: { plan: Progress; loans: LoanDetail[] }) {
  const update = usePlanUpdate();
  const [closing, setClosing] = useState(false);
  return (
    <section className="mt-4 space-y-3 text-sm" aria-label="Realizacja planu">
      <h3 className="font-semibold">
        {plan.strategy === "avalanche" ? "Lawina" : "Śnieżna kula"} · plan po
        racie z {month(plan.start_month)}
      </h3>
      <p className="font-semibold">
        {money(plan.credited)} z {money(plan.planned)} ·{" "}
        {Math.floor((100 * plan.credited) / plan.planned)}%
      </p>
      <progress
        aria-label="Wykonanie celów nadpłat"
        value={plan.credited}
        max={plan.planned}
        className="w-full"
      />
      <p>
        Każdy cel liczymy do 100%. Nadwyżka nie pokrywa innych miesięcy. Raty i
        prowizje nie zwiększają postępu.
      </p>
      <ul className="grid gap-3 md:grid-cols-2">
        {plan.goals.map((goal) => (
          <GoalRow
            key={goal.id}
            goal={goal}
            plan={plan}
            loan={loans.find((l) => l.id === goal.loan_id)}
          />
        ))}
      </ul>
      {!plan.archived &&
        (closing ? (
          <div className="space-y-2">
            <p>
              Plan pozostanie w historii bez możliwości edycji. Będzie można
              zapisać kolejny.
            </p>
            <button
              type="button"
              className="btn-primary"
              disabled={update.isPending}
              onClick={() =>
                update.mutate({
                  plan: plan.id,
                  version: plan.version,
                  archive: true,
                })
              }
            >
              Potwierdź archiwizację
            </button>
            <button
              type="button"
              className="btn-secondary ml-2"
              disabled={update.isPending}
              onClick={() => setClosing(false)}
            >
              Anuluj
            </button>
          </div>
        ) : (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setClosing(true)}
          >
            Archiwizuj plan
          </button>
        ))}
      {update.isError && <p role="alert">{problem(update.error)}</p>}
    </section>
  );
}

export function PayoffProgress({
  loans,
  open,
  toggle,
}: {
  loans: LoanDetail[];
  open: boolean;
  toggle: () => void;
}) {
  const query = useProgress(open);
  const current = query.data?.find((p) => !p.archived);
  return (
    <section className="card mt-4">
      <button
        className="font-semibold"
        type="button"
        aria-expanded={open}
        onClick={toggle}
      >
        Postęp planu spłaty {open ? "−" : "+"}
      </button>
      {open &&
        (query.isError ? (
          <div role="alert">
            Nie udało się odczytać planów.{" "}
            <button
              className="btn-secondary"
              onClick={() => void query.refetch()}
            >
              Ponów
            </button>
          </div>
        ) : query.isPending ? (
          <p role="status">Pobieranie planów…</p>
        ) : (
          <>
            {current ? (
              <Plan
                key={current.id + current.version}
                plan={current}
                loans={loans}
              />
            ) : (
              <p className="mt-3 text-sm">
                Brak aktywnego planu. Przygotuj plan spłaty w porównaniu
                strategii i zapisz wynik z nadpłatami.
              </p>
            )}
            {query.data
              .filter((p) => p.archived)
              .map((p) => (
                <details key={p.id} className="mt-3">
                  <summary className="cursor-pointer">
                    Archiwum · {month(p.start_month)} · {money(p.credited)} z{" "}
                    {money(p.planned)}
                  </summary>
                  <Plan plan={p} loans={loans} />
                </details>
              ))}
          </>
        ))}
    </section>
  );
}
