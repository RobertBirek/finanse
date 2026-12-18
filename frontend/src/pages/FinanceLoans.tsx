import { DebtOverview } from "../components/finance/loans/DebtOverview";
import { useAccounts } from "../api/finance";
import { PaymentReview } from "../components/finance/loans/PaymentReview";
import { LoanDocuments } from "../components/finance/loans/LoanDocuments";
import { StrategyPreview } from "../components/finance/loans/StrategyPreview";
import { OverpaymentPreview } from "../components/finance/loans/OverpaymentPreview";
import { useQueries } from "@tanstack/react-query";
import { useEffect } from "react";
import { Link, useSearchParams, useLocation } from "react-router-dom";
import { useAllegroPay } from "../api/allegroPay";
import { useCreditCards, type CreditCard } from "../api/creditCards";
import {
  useActiveLoanDetails,
  useCardStatementPlans,
  useLoans,
} from "../api/loans";
import { CardAllocations } from "../components/finance/CardAllocations";
import { CardPlanDetails } from "../components/finance/CardPlanDetails";
import { StatementPlan } from "../components/finance/loans/StatementPlan";
import { PageHeader } from "../components/PageHeader";
import api from "../lib/api";
import { formatCalendarDate, localDateIso, useLocalNow } from "../lib/date";
import { colorInk, entityColor } from "../lib/financeColors";
import { AllegroPayDetails } from "./FinanceAllegroPay";
import { LoanDetails } from "./FinanceLoanSettings";

const selectionKeys = ["loan", "allegro", "cardPlan", "statementPlan"] as const;
const collapsedSelectionKey = "selected";
type Selection = (typeof selectionKeys)[number];
type Tile = {
  kind: Selection;
  id: string;
  title: string;
  label: string;
  detail: () => React.ReactNode;
};
const settings = "/settings/finances/loans";

export function FinanceLoans() {
  const [params, setParams] = useSearchParams();
  const accounts = useAccounts();
  const loans = useLoans();
  const activeLoanDetails = useActiveLoanDetails(loans.data);
  const allegro = useAllegroPay();
  const statements = useCardStatementPlans();
  const cards = useCreditCards();
  const configured = (cards.data ?? []).filter((card) => card.configured);
  const cardDetails = useQueries({
    queries: configured.map(({ account_id }) => ({
      queryKey: ["finance", "credit-card", account_id],
      queryFn: async ({ signal }) =>
        (
          await api.get<CreditCard>(
            `/finance/accounts/${account_id}/credit-card`,
            { signal },
          )
        ).data,
    })),
  });

  const selection = selectionKeys.find((key) => params.has(key));
  const selectedId = selection ? params.get(selection) : null;
  const collapsed = !selection && params.get(collapsedSelectionKey) === "none";
  const tiles: Tile[] = [
    ...(loans.data ?? []).map((loan): Tile => ({
      kind: "loan",
      id: loan.id,
      title: loan.name,
      label: loan.is_active ? "Umowa aktywna" : "Umowa archiwalna",
      detail: () => <LoanDetails loanId={loan.id} />,
    })),
    ...(allegro.data ?? []).map((profile): Tile => ({
      kind: "allegro",
      id: profile.id,
      title: profile.account_name,
      label: "Allegro Pay",
      detail: () => <AllegroPayDetails profile={profile} />,
    })),
    ...cardDetails.flatMap(({ data }, index) => {
      const card = configured[index];
      if (!data) return [];
      return data.plans.map((plan): Tile => ({
        kind: "cardPlan",
        id: plan.id,
        title: plan.name,
        label: `${card.name} · ${plan.status === "active" ? "Plan karty" : "Plan zamknięty"}`,
        detail: () => (
          <div className="space-y-4">
            <CardPlanDetails
              accountId={card.account_id}
              plan={plan}
              configure={false}
            />
            <CardAllocations
              accountId={card.account_id}
              card={data}
              fixedPlanId={plan.id}
              targets={
                plan.status === "active"
                  ? [{ value: `plan:${plan.id}`, label: plan.name }]
                  : []
              }
            />
            <Link
              className="btn-secondary"
              to={`/settings/finances/cards/${encodeURIComponent(card.account_id)}`}
            >
              Ustawienia karty i harmonogramu
            </Link>
          </div>
        ),
      }));
    }),
    ...(statements.data ?? [])
      .slice()
      .sort((a, b) => b.period_end.localeCompare(a.period_end))
      .map((item): Tile => {
        const title =
          item.breakdown.installment_original_principal_pln == null
            ? "Pozycje rat z wyciągu Velo"
            : "Plan „Komfort” z wyciągu Velo";
        return {
          kind: "statementPlan",
          id: item.source_id,
          title,
          label: `Wyciąg · ${formatCalendarDate(item.period_end)}`,
          detail: () => <StatementPlan item={item} title={title} />,
        };
      }),
  ];

  const selected =
    tiles.find(({ kind, id }) => kind === selection && id === selectedId) ??
    (!selection && !collapsed
      ? tiles.find(
          ({ kind, id }) =>
            kind === "loan" &&
            id ===
              (loans.data?.find((loan) => loan.is_active)?.id ??
                loans.data?.[0]?.id),
        )
      : undefined);

  useEffect(() => {
    if (selection || collapsed || selected?.kind !== "loan") return;
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete(collapsedSelectionKey);
        next.set("loan", selected.id);
        return next;
      },
      { replace: true, preventScrollReset: true },
    );
  }, [collapsed, selected, selection, setParams]);

  const sources = [
    { name: "umów", queries: [loans] },
    { name: "Allegro Pay", queries: [allegro] },
    { name: "planów kart", queries: [cards, ...cardDetails] },
    { name: "planów z wyciągów", queries: [statements] },
  ];
  const loading = sources.some(({ queries }) =>
    queries.some((query) => query.isLoading),
  );
  const error = sources.some(({ queries }) =>
    queries.some((query) => query.isError),
  );
  const now = useLocalNow();
  const today = localDateIso(now);
  const horizon = new Date(now);
  const { hash } = useLocation();
  const selectedKey = selected && selected.kind + selected.id;
  useEffect(() => {
    if (hash === "#debt-details" && selectedKey)
      document
        .getElementById("debt-details")
        ?.scrollIntoView?.({ block: "start" });
  }, [hash, selectedKey]);
  const details = loans.isError
    ? []
    : activeLoanDetails.flatMap((q) => (q.data && !q.isError ? [q.data] : []));
  horizon.setDate(horizon.getDate() + 30);
  const horizonDate = localDateIso(horizon);
  const selectedDetail =
    selected?.kind === "loan"
      ? activeLoanDetails.find(
          (query) => query.data?.id === selected.id && !query.isError,
        )?.data
      : undefined;
  const upcoming = details
    .flatMap((data) =>
      data.installments
        .filter(
          (installment) =>
            installment.due_date >= today &&
            installment.due_date <= horizonDate &&
            installment.payment_status !== "paid",
        )
        .map((installment) => ({
          loanName: data.name,
          ...installment,
        })),
    )
    .sort((a, b) => a.due_date.localeCompare(b.due_date));

  function toggle(tile: Tile) {
    const isSelected = selection === tile.kind && selectedId === tile.id;
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        selectionKeys.forEach((key) => next.delete(key));
        next.delete(collapsedSelectionKey);
        if (tile.kind !== "loan" && isSelected)
          next.set(collapsedSelectionKey, "none");
        else next.set(tile.kind, tile.id);
        return next;
      },
      { preventScrollReset: true },
    );
  }

  return (
    <div className="page-workspace">
      <PageHeader
        title="Kredyty i pożyczki"
        actions={
          <Link
            className="btn-secondary"
            to={`${settings}${selected?.kind === "loan" ? `?loan=${encodeURIComponent(selected.id)}` : ""}`}
          >
            Ustawienia kredytów i pożyczek
          </Link>
        }
      />
      <DebtOverview
        loading={
          loading ||
          accounts.isLoading ||
          activeLoanDetails.some((q) => q.isLoading)
        }
        incomplete={
          error || accounts.isError || activeLoanDetails.some((q) => q.isError)
        }
        today={today}
        loans={loans.isError ? [] : (loans.data ?? [])}
        details={details}
        accounts={accounts.isError ? [] : (accounts.data ?? [])}
        profiles={allegro.isError ? [] : (allegro.data ?? [])}
        cards={cards.isError ? [] : (cards.data ?? [])}
        cardDetails={cardDetails.flatMap((q) =>
          q.data && !q.isError ? [q.data] : [],
        )}
        observations={statements.data?.length ?? 0}
      />
      {accounts.isError && (
        <button
          className="btn-secondary mb-4"
          onClick={() => void accounts.refetch()}
        >
          Ponów odczyt rachunków
        </button>
      )}
      {!loans.isError && <PaymentReview loans={details} />}
      {loans.data && loans.data.length > 0 && (
        <LoanDocuments loans={loans.data} />
      )}
      <OverpaymentPreview loan={selectedDetail} />
      <StrategyPreview loans={details} />
      <section className="card mt-4" aria-label="Nadchodzące raty">
        <h2 className="text-lg font-semibold text-white">
          Nadchodzące raty (30 dni)
        </h2>
        {loans.isLoading ? (
          <p role="status" className="mt-2 text-sm text-gray-400">
            Ładowanie umów…
          </p>
        ) : loans.isError ? (
          <p role="alert" className="mt-2 text-sm text-red-300">
            Nie udało się pobrać umów. Nie możemy określić nadchodzących rat.
          </p>
        ) : activeLoanDetails.some((query) => query.isLoading) ? (
          <p className="mt-2 text-sm text-gray-400">Ładowanie rat…</p>
        ) : null}
        {!loans.isLoading &&
        !loans.isError &&
        activeLoanDetails.some((query) => query.isError) ? (
          <p role="alert" className="mt-2 text-sm text-red-300">
            Nie udało się pobrać części aktywnych harmonogramów. Widoczne
            pozycje mogą być niepełne.
          </p>
        ) : null}
        {!loans.isLoading && !loans.isError && upcoming.length ? (
          <ul className="mt-3 space-y-2 text-sm">
            {upcoming.map((installment) => (
              <li key={installment.id}>
                {installment.due_date} · {installment.loanName} · rata{" "}
                {installment.number} ·{" "}
                <strong>{formatCalendarDate(installment.due_date)}</strong> ·{" "}
                {installment.payment_status === "partial"
                  ? "Częściowo pokryta"
                  : "Niepokryta"}
              </li>
            ))}
          </ul>
        ) : !loans.isLoading &&
          !loans.isError &&
          loans.data !== undefined &&
          !activeLoanDetails.some(
            (query) => query.isLoading || query.isError,
          ) ? (
          <p className="mt-2 text-sm text-gray-400">
            Brak niepokrytych rat z terminem w najbliższych 30 dniach.
          </p>
        ) : null}
      </section>
      <section className="my-6" aria-label="Wybór zobowiązania">
        <div className="finance-account-strip px-1 py-1">
          {tiles.map((tile) => {
            const key = `${tile.kind}:${tile.id}`;
            const color = entityColor(key);
            return (
              <button
                key={key}
                type="button"
                className="finance-account-chip finance-account-filter"
                style={{ borderColor: color }}
                aria-pressed={tile === selected}
                onClick={() => toggle(tile)}
              >
                <span
                  aria-hidden="true"
                  className="finance-bank-mark"
                  style={{ backgroundColor: color, color: colorInk(color) }}
                >
                  {tile.title.slice(0, 1).toUpperCase()}
                </span>
                <span>
                  <small>{tile.label}</small>
                  <strong>{tile.title}</strong>
                </span>
              </button>
            );
          })}
        </div>
        {loading ? <p role="status">Ładowanie zobowiązań…</p> : null}
        {sources.map(({ name, queries }) =>
          queries.some((query) => query.isError) ? (
            <p role="alert" key={name}>
              Nie udało się pobrać danych dla {name}.{" "}
              <button
                type="button"
                className="underline"
                onClick={() => {
                  queries
                    .filter((query) => query.isError)
                    .forEach((query) => void query.refetch());
                }}
              >
                Ponów
              </button>
            </p>
          ) : null,
        )}
      </section>
      {selected ? (
        <section
          id="debt-details"
          key={`${selected.kind}:${selected.id}`}
          aria-label={`Szczegóły: ${selected.title}`}
        >
          {selected.detail()}
        </section>
      ) : selection && !loading ? (
        <p>Wybrane zobowiązanie jest niedostępne. Wybierz inny kafelek.</p>
      ) : !loading && !error ? (
        <p>
          {tiles.length
            ? "Wybierz kafelek, aby zobaczyć szczegóły."
            : "Brak umów i planów ratalnych."}{" "}
          <Link className="underline" to={settings}>
            Dodaj umowę w Ustawieniach
          </Link>
          .
        </p>
      ) : null}
    </div>
  );
}
