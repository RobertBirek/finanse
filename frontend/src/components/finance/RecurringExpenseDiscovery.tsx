import { useState } from "react";
import { Link } from "react-router-dom";
import {
  useDiscoveredExpenses,
  useSeriesDecision,
} from "../../api/bankImports";
import {
  useScheduledFinanceItems,
  type Account,
  type Category,
} from "../../api/finance";
import { SubscriptionSignals } from "./SubscriptionSignals";
import { RecurringExpenseProposal } from "./imports/RecurringExpenseProposal";
import { sourceMoney } from "./imports/importPresentation";

interface Props {
  accounts: Account[];
  categories: Category[];
}

export function RecurringExpenseDiscovery(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <section className="card space-y-3">
      <div className="finance-section-heading">
        <h2>Propozycje wydatków cyklicznych</h2>
        <button
          type="button"
          className="btn-secondary"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? "Zwiń propozycje" : "Sprawdź propozycje"}
        </button>
      </div>
      {open && <DiscoveredExpenses {...props} />}
    </section>
  );
}

function DiscoveredExpenses({ accounts, categories }: Props) {
  const query = useDiscoveredExpenses();
  const schedules = useScheduledFinanceItems();
  const decision = useSeriesDecision();
  const [selected, setSelected] = useState<string | null>(null);
  const subscriptions = query.data?.pages[0]?.subscriptions ?? [];
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <>
      <p className="text-sm text-gray-500">
        Propozycje na podstawie zaksięgowanych wyciągów z aktywnych kont
        budżetowych.
      </p>
      {query.isLoading && <p role="status">Sprawdzanie wydatków…</p>}
      {query.isError && (
        <p role="alert">
          Nie udało się pobrać propozycji.{" "}
          <button
            className="btn-secondary"
            onClick={() =>
              query.isFetchNextPageError
                ? query.fetchNextPage()
                : query.refetch()
            }
          >
            Spróbuj ponownie
          </button>
        </p>
      )}
      <SubscriptionSignals items={subscriptions} accounts={accounts} />
      {query.isSuccess && items.length === 0 && !subscriptions.length && (
        <p>
          {query.hasNextPage
            ? "W tej części historii nie znaleziono propozycji."
            : "Brak propozycji w sprawdzonej historii."}
        </p>
      )}
      <ul className="space-y-3">
        {items.map((item) => {
          const proposal = item.analysis.proposal;
          if (!proposal) return null;
          const expanded = selected === item.import_evidence_id;
          return (
            <li key={item.import_evidence_id} className="space-y-2">
              <div className="flex flex-wrap items-center gap-3">
                <strong>{proposal.merchant}</strong>
                <span>
                  {accounts.find((a) => a.id === item.account_id)?.name}
                </span>
                <span>
                  {proposal.frequency === "monthly" ? "Co miesiąc" : "Co rok"} ·{" "}
                  {proposal.amount_minor == null
                    ? "Zmienna kwota"
                    : sourceMoney(
                        Math.abs(proposal.amount_minor),
                        proposal.currency,
                      )}
                </span>
                <Link
                  to={`/finances/transactions?detail=${encodeURIComponent(item.transaction_id)}`}
                >
                  Transakcja źródłowa
                </Link>
                <button
                  type="button"
                  className="btn-secondary"
                  aria-expanded={expanded}
                  onClick={() =>
                    setSelected(expanded ? null : item.import_evidence_id)
                  }
                >
                  {expanded ? "Zwiń" : "Przejrzyj"} · {proposal.merchant}
                </button>
              </div>
              {expanded && proposal.currency === "PLN" && (
                <fieldset disabled={decision.isPending} className="space-y-2">
                  <legend>Do porównania</legend>
                  {(schedules.data ?? [])
                    .filter(
                      (s) =>
                        s.account_id === item.account_id &&
                        s.currency === proposal.currency &&
                        s.is_active &&
                        s.type === "expense",
                    )
                    .map((s) => (
                      <button
                        className="btn-secondary"
                        key={s.id}
                        onClick={() =>
                          decision.mutate({
                            evidenceId: item.import_evidence_id,
                            action: "link",
                            schedule_id: s.id,
                          })
                        }
                      >
                        Powiąż z {s.name} · dzień {s.due_day}
                      </button>
                    ))}
                  <button
                    className="btn-secondary"
                    onClick={() =>
                      decision.mutate({
                        evidenceId: item.import_evidence_id,
                        action: "manual",
                      })
                    }
                  >
                    Oznacz jako ręczną
                  </button>
                  {decision.isError && (
                    <p role="alert">
                      Nie zapisano decyzji. Odśwież propozycje.
                    </p>
                  )}
                </fieldset>
              )}
              {expanded && (
                <RecurringExpenseProposal
                  batchId={item.batch_id}
                  rowId={item.row_id}
                  accountId={item.account_id}
                  importEvidenceId={item.import_evidence_id}
                  initialResult={item.analysis}
                  accounts={accounts}
                  categories={categories}
                />
              )}
            </li>
          );
        })}
      </ul>
      {query.hasNextPage && !query.isError && (
        <button
          className="btn-secondary"
          type="button"
          disabled={query.isFetching}
          onClick={() => query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Sprawdzanie…" : "Sprawdź kolejne"}
        </button>
      )}
    </>
  );
}
