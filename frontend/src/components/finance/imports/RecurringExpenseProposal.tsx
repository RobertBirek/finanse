import { useEffect, useRef, useState, type FormEvent } from "react";
import { isAxiosError } from "axios";
import {
  parsePlnToGrosze,
  useCreateConditionalRecurringObligationFromImport,
  type Account,
  type Category,
  type ConditionalRecurringObligationFromImportInput,
} from "../../../api/finance";
import { ScheduledItemForm } from "../ScheduledItemForm";
import {
  useRecurringExpenseProposal,
  type RecurringExpenseProposalResponse,
  type RecurringExpenseProposal as RecurringProposal,
} from "../../../api/bankImports";
import { sourceMoney } from "./importPresentation";

export function RecurringExpenseProposal({
  batchId,
  rowId,
  accountId,
  importEvidenceId,
  initialResult,
  accounts,
  categories,
}: {
  batchId: string;
  rowId: string;
  accountId: string;
  importEvidenceId?: string | null;
  initialResult?: RecurringExpenseProposalResponse;
  accounts: Account[];
  categories: Category[];
}) {
  const proposal = useRecurringExpenseProposal();
  const [requestedFor, setRequestedFor] = useState<string | null>(null);
  const [showDraft, setShowDraft] = useState(false);
  const requestKey = `${batchId}:${rowId}:${accountId}`;

  useEffect(() => {
    setRequestedFor(null);
    setShowDraft(false);
  }, [requestKey]);

  const result = requestedFor === requestKey ? proposal.data : initialResult;
  return (
    <section
      className="space-y-3 rounded-lg border border-gray-200 p-3 text-sm dark:border-gray-700"
      aria-label="Sugestia pozycji cyklicznej"
    >
      <h3 className="font-medium">Sugestia pozycji cyklicznej</h3>
      <p className="text-gray-500 dark:text-gray-400">
        Odczyt nie zapisuje harmonogramu ani transakcji. Sugestia wymaga
        osobnego sprawdzenia i zapisu formularza.
      </p>
      {!requestedFor && !initialResult ? (
        <button
          className="btn-secondary"
          type="button"
          disabled={proposal.isPending}
          onClick={() => {
            setShowDraft(false);
            setRequestedFor(requestKey);
            proposal.mutate({ batchId, rowId, accountId });
          }}
        >
          Sprawdź sugestię cykliczności
        </button>
      ) : null}
      {proposal.isPending && requestedFor === requestKey ? (
        <p role="status">Sprawdzanie potwierdzonych obserwacji…</p>
      ) : null}
      {proposal.error && requestedFor === requestKey ? (
        <>
          <p role="alert">
            Nie udało się odczytać sugestii. Możesz ponowić sprawdzenie.
          </p>
          <button
            className="btn-secondary"
            type="button"
            disabled={proposal.isPending}
            onClick={() => proposal.mutate({ batchId, rowId, accountId })}
          >
            Ponów sprawdzenie sugestii
          </button>
        </>
      ) : null}
      {result ? (
        <>
          {result.status === "proposed" && result.proposal ? (
            <>
              <p>
                Możliwy nowy harmonogram:{" "}
                <strong>{result.proposal.merchant}</strong>
                {" · "}
                {result.proposal.frequency === "monthly"
                  ? "co miesiąc"
                  : "co rok"}
                {" · "}
                {result.proposal.amount_kind === "stable" &&
                result.proposal.amount_minor !== null
                  ? sourceMoney(
                      Math.abs(result.proposal.amount_minor),
                      result.proposal.currency,
                    )
                  : "zmienna kwota"}
              </p>
              <p className="text-gray-500 dark:text-gray-400">
                Nie wyznaczono terminu na podstawie dat bankowych. Ustaw go
                ręcznie w formularzu.
              </p>
              <EvidenceList evidence={result.evidence} />
              {result.proposal.currency !== "PLN" &&
              result.proposal.amount_minor == null ? (
                <p>
                  Utworzenie zobowiązania walutowego z wyciągu wymaga stałej
                  kwoty.
                </p>
              ) : result.proposal.currency !== "PLN" ? (
                <ForeignCurrencyObligationForm
                  key={`${requestKey}:${importEvidenceId ?? ""}:${result.existing_conditional_obligation_snapshot ?? ""}`}
                  proposal={result.proposal}
                  accountId={accountId}
                  importEvidenceId={importEvidenceId}
                  existingObligations={
                    result.existing_conditional_obligations ?? []
                  }
                  existingObligationSnapshot={
                    result.existing_conditional_obligation_snapshot ?? null
                  }
                  accounts={accounts}
                  onRefresh={() => {
                    setRequestedFor(requestKey);
                    proposal.mutate({ batchId, rowId, accountId });
                  }}
                />
              ) : !showDraft ? (
                <button
                  className="btn-secondary"
                  type="button"
                  onClick={() => setShowDraft(true)}
                >
                  Przygotuj edytowalny formularz harmonogramu
                </button>
              ) : (
                <ScheduledItemForm
                  seriesEvidenceId={
                    initialResult ? importEvidenceId : undefined
                  }
                  mode="create"
                  accounts={accounts}
                  categories={categories}
                  initialDraft={{
                    name: result.proposal.merchant,
                    account_id: accountId,
                    cadence: result.proposal.frequency,
                    due_day: "",
                    amount_method:
                      result.proposal.amount_kind === "stable"
                        ? "fixed"
                        : "last_actual",
                    fixed_amount_pln:
                      result.proposal.amount_kind === "stable" &&
                      result.proposal.amount_minor !== null
                        ? Math.abs(result.proposal.amount_minor)
                        : null,
                  }}
                  onCancel={() => setShowDraft(false)}
                  onSuccess={() => setShowDraft(false)}
                />
              )}
            </>
          ) : (
            <>
              <p>
                Brak bezpiecznej sugestii do utworzenia nowego harmonogramu.
              </p>
              {result.reason ? (
                <p className="text-gray-500 dark:text-gray-400">
                  Powód: {result.reason}
                </p>
              ) : null}
              <EvidenceList evidence={result.evidence} />
            </>
          )}
        </>
      ) : null}
    </section>
  );
}

function ForeignCurrencyObligationForm({
  proposal,
  accountId,
  importEvidenceId,
  existingObligations,
  existingObligationSnapshot,
  accounts,
  onRefresh,
}: {
  proposal: RecurringProposal;
  accountId: string;
  importEvidenceId?: string | null;
  existingObligations: Array<{
    id: string;
    name: string;
    cadence: "monthly" | "annual";
    due_day: number;
    primary_amount_minor: number;
    primary_currency: "PLN" | "EUR" | "USD";
  }>;
  existingObligationSnapshot: string | null;
  accounts: Account[];
  onRefresh: () => void;
}) {
  const create = useCreateConditionalRecurringObligationFromImport();
  const [conditionKey, setConditionKey] = useState("");
  const [cadence, setCadence] = useState<"monthly" | "annual">(
    proposal.frequency,
  );
  const [dueMonth, setDueMonth] = useState("");
  const [dueDay, setDueDay] = useState("");
  const [fallbackId, setFallbackId] = useState("");
  const [fallbackAmount, setFallbackAmount] = useState("");
  const lastRequest = useRef<{ payload: string; key: string } | null>(null);
  const [existingConfirmed, setExistingConfirmed] = useState(false);
  const fallback = accounts.find((account) => account.id === fallbackId);
  const primary = accounts.find((account) => account.id === accountId);
  const canSubmit =
    conditionKey.trim() &&
    Number(dueDay) >= 1 &&
    Number(dueDay) <= 28 &&
    (cadence === "monthly" ||
      (Number(dueMonth) >= 1 && Number(dueMonth) <= 12)) &&
    importEvidenceId &&
    fallback &&
    fallback.id !== accountId;
  const requiresExistingConfirmation = existingObligations.length > 0;
  const staleConfirmation =
    isAxiosError<{ detail?: { code?: string } }>(create.error) &&
    create.error.response?.data?.detail?.code ===
      "existing_obligations_confirmation_stale";
  function submit(event: FormEvent) {
    event.preventDefault();
    const parsedFallback = fallbackAmount
      ? parsePlnToGrosze(fallbackAmount)
      : null;
    if (
      !canSubmit ||
      !fallback ||
      proposal.amount_minor == null ||
      !importEvidenceId ||
      create.isPending ||
      create.isSuccess ||
      staleConfirmation ||
      (fallbackAmount.trim() !== "" && parsedFallback === null) ||
      (requiresExistingConfirmation && !existingConfirmed)
    )
      return;
    const input: ConditionalRecurringObligationFromImportInput = {
      name: proposal.merchant,
      condition_key: conditionKey.trim(),
      condition_state: "unknown",
      cadence,
      due_month: cadence === "annual" ? Number(dueMonth) : null,
      due_day: Number(dueDay),
      primary_account_id: accountId,
      primary_amount_minor: Math.abs(proposal.amount_minor),
      primary_currency: proposal.currency,
      fallback_account_id: fallback.id,
      fallback_amount_minor: parsedFallback,
      fallback_currency: fallback.currency as "PLN" | "EUR" | "USD",
      import_evidence_id: importEvidenceId,
      existing_obligation_ids: existingObligations.map(
        (obligation) => obligation.id,
      ),
      existing_obligation_snapshot: existingObligationSnapshot,
    };
    const payload = JSON.stringify(input);
    if (lastRequest.current?.payload !== payload) {
      lastRequest.current = { payload, key: crypto.randomUUID() };
    }
    create.mutate({ input, idempotencyKey: lastRequest.current.key });
  }
  return (
    <form
      onSubmit={submit}
      className="space-y-3 rounded border border-amber-500/30 p-3"
    >
      <p role="alert" className="text-sm text-amber-300">
        To warunkowe zobowiązanie w {proposal.currency}, bez kursu i kwoty PLN.
        Nie tworzy transakcji ani harmonogramu księgowego.
      </p>
      <p className="text-sm text-gray-400">
        Rachunek podstawowy: {primary?.name ?? "z wyciągu"} ·{" "}
        {sourceMoney(Math.abs(proposal.amount_minor ?? 0), proposal.currency)}
      </p>
      {!importEvidenceId ? (
        <p role="alert" className="text-sm text-amber-300">
          Brak jednoznacznego dowodu importu. Nie można bezpiecznie zapisać
          zobowiązania.
        </p>
      ) : null}
      {staleConfirmation ? (
        <div>
          <p role="alert">
            Lista istniejących zobowiązań zmieniła się. Sprawdź ją ponownie
            przed zapisem.
          </p>
          <button type="button" className="btn-secondary" onClick={onRefresh}>
            Odśwież listę zobowiązań
          </button>
        </div>
      ) : create.error ? (
        <p role="alert">
          Nie udało się zapisać zobowiązania. Możesz ponowić zapis.
        </p>
      ) : null}
      {create.isSuccess ? <p role="status">Zapisano zobowiązanie.</p> : null}
      {requiresExistingConfirmation ? (
        <section
          aria-label="Istniejące warunkowe zobowiązania"
          className="space-y-2 rounded border p-2"
        >
          <p>Istniejące zobowiązania na tym rachunku i w tej walucie:</p>
          <ul className="list-inside list-disc">
            {existingObligations.map((obligation) => (
              <li key={obligation.id}>
                {obligation.name} ·{" "}
                {sourceMoney(
                  obligation.primary_amount_minor,
                  obligation.primary_currency,
                )}
                {" · "}
                {obligation.cadence === "annual" ? "co rok" : "co miesiąc"}
                {" · "}dzień {obligation.due_day}
              </li>
            ))}
          </ul>
          <label className="flex gap-2">
            <input
              type="checkbox"
              checked={existingConfirmed}
              onChange={(event) => setExistingConfirmed(event.target.checked)}
            />
            Potwierdzam, że nowe zobowiązanie jest odrębne.
          </label>
        </section>
      ) : null}
      <label className="block text-sm text-gray-400">
        Warunek
        <input
          className="input mt-1"
          value={conditionKey}
          onChange={(event) => setConditionKey(event.target.value)}
          placeholder="Opisz, co wybiera rachunek"
        />
      </label>
      <label className="block text-sm text-gray-400">
        Częstotliwość
        <select
          className="input mt-1"
          value={cadence}
          onChange={(event) =>
            setCadence(event.target.value as "monthly" | "annual")
          }
        >
          <option value="monthly">Co miesiąc</option>
          <option value="annual">Co rok</option>
        </select>
      </label>
      {cadence === "annual" ? (
        <label className="block text-sm text-gray-400">
          Miesiąc terminu
          <select
            className="input mt-1"
            value={dueMonth}
            onChange={(event) => setDueMonth(event.target.value)}
          >
            <option value="">Wybierz ręcznie</option>
            {Array.from({ length: 12 }, (_, index) => (
              <option key={index + 1} value={index + 1}>
                {index + 1}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      <label className="block text-sm text-gray-400">
        Termin (dzień 1–28)
        <input
          className="input mt-1"
          type="number"
          min="1"
          max="28"
          value={dueDay}
          onChange={(event) => setDueDay(event.target.value)}
        />
      </label>
      <label className="block text-sm text-gray-400">
        Rachunek zapasowy
        <select
          className="input mt-1"
          value={fallbackId}
          onChange={(event) => setFallbackId(event.target.value)}
        >
          <option value="">Wybierz ręcznie</option>
          {accounts
            .filter((account) => account.is_active && account.is_budget_account)
            .map((account) => (
              <option key={account.id} value={account.id}>
                {account.name} ({account.currency})
              </option>
            ))}
        </select>
      </label>
      <label className="block text-sm text-gray-400">
        Kwota zapasowa w {fallback?.currency ?? "walucie rachunku"} (opcjonalna)
        <input
          className="input mt-1"
          value={fallbackAmount}
          onChange={(event) => setFallbackAmount(event.target.value)}
        />
      </label>
      <button
        className="btn-primary"
        disabled={
          !canSubmit ||
          create.isPending ||
          create.isSuccess ||
          staleConfirmation ||
          (requiresExistingConfirmation && !existingConfirmed)
        }
      >
        Zapisz warunkowe zobowiązanie
      </button>
    </form>
  );
}

function EvidenceList({
  evidence,
}: {
  evidence: Array<{
    strong_identity: string;
    occurred_on: string;
    amount_minor: number;
    currency: string;
  }>;
}) {
  if (evidence.length === 0) return null;
  return (
    <section aria-label="Dowody sugestii">
      <h4 className="font-medium">{evidence.length} potwierdzone obserwacje</h4>
      <ul className="mt-1 list-inside list-disc text-gray-500 dark:text-gray-400">
        {evidence.map((item) => (
          <li key={item.strong_identity}>
            {item.occurred_on} ·{" "}
            {sourceMoney(Math.abs(item.amount_minor), item.currency)}
          </li>
        ))}
      </ul>
    </section>
  );
}
