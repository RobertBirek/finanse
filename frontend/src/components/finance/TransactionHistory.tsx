import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  useDeleteTransaction,
  useUpdateTransaction,
  type Account,
  type Transaction,
} from "../../api/finance";
import { formatPLN, formatPostingAmount } from "../../lib/format";
import { TransactionDateLabel } from "./TransactionDateLabel";
import { TransactionDatesDialog } from "./TransactionDatesDialog";
import { TransactionCategorizationDialog } from "./TransactionCategorizationDialog";
import { ActionDisclosure } from "../ActionDisclosure";
import { ConfirmDialog } from "../ConfirmDialog";
import { IconButton } from "../IconButton";
import { AssignmentOriginLabel } from "./AssignmentOriginLabel";
import { TransactionAnnotationsDialog } from "./TransactionAnnotationsDialog";
import { apiErrorDetail } from "./financeError";
type TransactionHistoryMetadata = {
  ledger_editable?: boolean;
  ledger_lock_reason?: string | null;
  import_batch_id?: string | null;
  financial_document_ids?: string[];
};

type HistoryTransaction = Transaction & TransactionHistoryMetadata;

function TransactionHistoryActions({
  transaction,
}: {
  transaction: HistoryTransaction;
}) {
  const documentIds = transaction.financial_document_ids ?? [];
  const reason =
    transaction.ledger_lock_reason ?? "Edycja księgowa zablokowana";
  return (
    <>
      {transaction.ledger_editable === false ? (
        <IconButton
          icon="lock"
          label="Powód blokady edycji"
          tooltip={reason}
          aria-description={reason}
          revealTooltipOnClick
        />
      ) : null}
      {transaction.import_batch_id ? (
        <HistorySourceButton
          icon="import"
          label="Import bankowy"
          to={`/finances/imports/${encodeURIComponent(transaction.import_batch_id)}`}
        />
      ) : null}
      {documentIds.map((documentId, index) => (
        <HistorySourceButton
          icon="document"
          key={documentId}
          label={
            documentIds.length === 1
              ? "Powiązana z fakturą"
              : `Powiązana z fakturą ${index + 1}`
          }
          to={`/finances/documents?bill=${encodeURIComponent(documentId)}`}
        />
      ))}
    </>
  );
}

function HistorySourceButton({
  icon,
  label,
  to,
}: {
  icon: "import" | "document";
  label: string;
  to: string;
}) {
  const navigate = useNavigate();
  return <IconButton icon={icon} label={label} onClick={() => navigate(to)} />;
}

export function TransactionList({
  accountId,
  currency,
  accounts,
  onDetails,
  onEdit,
  onRecurringSchedule,
  transactions,
  loading,
  error,
}: {
  accountId?: string;
  currency?: string;
  accounts?: Account[];
  onDetails?: (id: string) => void;
  onEdit?: (id: string) => void;
  onRecurringSchedule?: (transaction: Transaction) => void;
  transactions: Transaction[] | undefined;
  loading: boolean;
  error: boolean;
}) {
  const updateMutation = useUpdateTransaction();
  const deleteMutation = useDeleteTransaction();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDate, setEditDate] = useState("");
  const [dateTarget, setDateTarget] = useState<Transaction | null>(null);
  const [categoryTarget, setCategoryTarget] = useState<string | null>(null);
  const [annotationTarget, setAnnotationTarget] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Transaction | null>(null);

  const updateError = apiErrorDetail(updateMutation.error);
  const deleteError = apiErrorDetail(deleteMutation.error);

  useEffect(() => {
    if (
      updateMutation.isSuccess &&
      updateMutation.variables?.id === editingId
    ) {
      setEditingId(null);
    }
  }, [updateMutation.isSuccess, updateMutation.variables, editingId]);

  function startEdit(transaction: Transaction) {
    if (transaction.type === "opening_balance") return;
    setEditingId(transaction.id);
    setEditDate(transaction.transaction_date);
  }

  function cancelEdit() {
    setEditingId(null);
  }

  function saveEdit(transaction: Transaction) {
    if (transaction.type === "opening_balance") return;
    updateMutation.mutate({
      id: transaction.id,
      ...(transaction.date_metadata ? {} : { transaction_date: editDate }),
    });
  }

  if (loading) {
    return (
      <div className="flex justify-center py-8">
        <div className="h-6 w-6 animate-spin rounded-full border-2 border-advisor-500 border-t-transparent" />
      </div>
    );
  }

  if (error) {
    return (
      <p className="py-4 text-sm text-red-400">
        Nie udało się pobrać transakcji.
      </p>
    );
  }

  if (!transactions || transactions.length === 0) {
    return (
      <p className="py-4 text-center text-sm text-gray-500">
        Brak transakcji dla tego konta.
      </p>
    );
  }

  return (
    <div className="space-y-1">
      {deleteTarget && (
        <ConfirmDialog
          title="Usuń transakcję"
          onCancel={() => setDeleteTarget(null)}
          pendingMessage={
            deleteMutation.isPending ? "Usuwanie transakcji…" : undefined
          }
          error={
            deleteMutation.isError
              ? (deleteError ?? "Nie udało się usunąć transakcji.")
              : null
          }
          onConfirm={() => {
            if (!deleteMutation.isPending)
              deleteMutation.mutate(deleteTarget.id, {
                onSuccess: () => setDeleteTarget(null),
              });
          }}
        >
          Czy chcesz usunąć transakcję „{deleteTarget.description}”?
        </ConfirmDialog>
      )}
      {annotationTarget ? (
        <TransactionAnnotationsDialog
          transactionId={annotationTarget}
          onClose={() => setAnnotationTarget(null)}
        />
      ) : null}
      {categoryTarget ? (
        <TransactionCategorizationDialog
          id={categoryTarget}
          onClose={() => setCategoryTarget(null)}
        />
      ) : null}
      {dateTarget ? (
        <TransactionDatesDialog
          transaction={dateTarget}
          onClose={() => setDateTarget(null)}
        />
      ) : null}
      {transactions.map((transaction) => {
        const historyTransaction = transaction as HistoryTransaction;
        const posting = transaction.postings.find(
          (item) =>
            item.account_id !== null &&
            (!accountId || item.account_id === accountId) &&
            (!currency || item.source_currency === currency),
        );
        const isIncome = posting?.direction === "credit";
        const sourceCurrency = posting?.source_currency;
        const formattedAmount = formatPostingAmount(posting);
        const baseAmount =
          posting && sourceCurrency !== "PLN"
            ? `Równowartość: ${formatPLN(posting.base_amount_pln)} PLN`
            : null;
        const isOpening = transaction.type === "opening_balance";
        const isEditing = editingId === transaction.id && !isOpening;
        const isUpdating =
          updateMutation.isPending &&
          updateMutation.variables?.id === transaction.id;
        const isDeleting =
          deleteMutation.isPending &&
          deleteMutation.variables === transaction.id;
        const rowUpdateError =
          updateMutation.variables?.id === transaction.id ? updateError : null;
        const rowDeleteError =
          !deleteTarget && deleteMutation.variables === transaction.id
            ? deleteError
            : null;

        if (isEditing) {
          return (
            <div
              key={transaction.id}
              className="rounded-sm bg-gray-800/30 p-2.5 transition-colors hover:bg-gray-800/50"
            >
              <div className="mb-2 flex items-center justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm text-gray-200">
                    {transaction.effective_description ||
                      transaction.description}
                  </p>
                  <p className="text-xs text-gray-500">
                    <TransactionDateLabel transaction={transaction} />
                    {transaction.type}
                  </p>
                </div>
                <p
                  className={`shrink-0 font-mono text-sm font-medium ${isIncome ? "text-green-400" : "text-red-400"}`}
                >
                  {posting && (isIncome ? "+" : "−")}
                  {posting
                    ? `${formatPLN(posting.source_amount)} ${sourceCurrency}`
                    : "Kwota niedostępna"}
                  {baseAmount && (
                    <span className="block text-xs font-normal text-gray-400">
                      {baseAmount}
                    </span>
                  )}
                </p>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor={`transaction-date-${transaction.id}`}
                    className="mb-1 block text-xs text-gray-400"
                  >
                    {transaction.date_metadata
                      ? "Data księgowania (korekta osobno)"
                      : "Data"}
                  </label>
                  <input
                    id={`transaction-date-${transaction.id}`}
                    type="date"
                    value={editDate}
                    disabled={!!transaction.date_metadata}
                    onChange={(event) => setEditDate(event.target.value)}
                    className="w-full rounded-sm border border-gray-700 bg-gray-900 px-2 py-1.5 text-sm text-white"
                  />
                </div>
              </div>
              <div className="mt-3 flex gap-2">
                <button
                  type="button"
                  onClick={() => saveEdit(transaction)}
                  disabled={isUpdating}
                  className="btn-primary px-3 py-1.5 text-sm disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Zapisz
                </button>
                <button
                  type="button"
                  onClick={cancelEdit}
                  disabled={isUpdating}
                  className="btn-secondary px-3 py-1.5 text-sm disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Anuluj
                </button>
              </div>
              {rowUpdateError ? (
                <p className="mt-2 text-xs text-red-400">{rowUpdateError}</p>
              ) : null}
            </div>
          );
        }

        return (
          <div
            key={transaction.id}
            className={`${onEdit ? "transaction-history-row" : "flex flex-wrap items-center justify-between gap-3"} rounded-sm bg-gray-800/30 p-2.5 transition-colors hover:bg-gray-800/50`}
          >
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm text-gray-200">
                {transaction.effective_description || transaction.description}
              </p>
              <AssignmentOriginLabel origin={transaction.assignment_origin} />
              {transaction.annotations?.project_name ? (
                <p className="text-xs text-gray-400 [overflow-wrap:anywhere]">
                  Projekt: {transaction.annotations.project_name}
                </p>
              ) : null}
              {transaction.annotations?.tags.length ? (
                <div className="mt-1 flex flex-wrap gap-1">
                  {transaction.annotations.tags.map((tag) => (
                    <span
                      key={tag.id}
                      className="max-w-full rounded-sm border border-gray-700 px-1.5 py-0.5 text-xs text-gray-300 [overflow-wrap:anywhere]"
                    >
                      {tag.name}
                    </span>
                  ))}
                </div>
              ) : null}
              <p className="text-xs text-gray-500">
                <TransactionDateLabel transaction={transaction} />
                {isOpening ? "Bilans otwarcia" : transaction.type}
                {accounts &&
                  posting &&
                  ` · ${accounts.find((account) => account.id === posting.account_id)?.name ?? "Konto archiwalne"}`}
              </p>
            </div>
            <p
              className={`${onEdit ? "transaction-history-amount" : "shrink-0"} font-mono text-sm font-medium ${isIncome ? "text-green-400" : "text-red-400"}`}
            >
              {formattedAmount}
              {transaction.matched_category_amount_pln != null ? (
                <span className="block text-xs font-normal text-gray-400">
                  W tej kategorii{" "}
                  {formatPLN(transaction.matched_category_amount_pln)} PLN
                </span>
              ) : null}
              {baseAmount && (
                <span className="block text-xs font-normal text-gray-400">
                  {baseAmount}
                </span>
              )}
            </p>
            {onEdit ? (
              <div className="flex items-center gap-2">
                {transaction.type === "expense" &&
                transaction.source === "bank_import" &&
                transaction.import_batch_id &&
                transaction.import_row_id &&
                transaction.import_posting_id &&
                onRecurringSchedule ? (
                  <IconButton
                    icon="recurring"
                    label={`Ustaw jako cykliczną: ${transaction.description}`}
                    tooltip="Ustaw jako cykliczną"
                    onClick={() => onRecurringSchedule(transaction)}
                  />
                ) : null}
                <UnifiedTransactionActions
                  transaction={historyTransaction}
                  openingAccountId={isOpening ? posting?.account_id : undefined}
                  deleting={isDeleting || deleteMutation.isPending}
                  onDetails={onDetails}
                  onEdit={onEdit}
                  onDelete={() => {
                    if (deleteMutation.isError) deleteMutation.reset();
                    setDeleteTarget(transaction);
                  }}
                />
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {isOpening && posting?.account_id ? (
                  <Link
                    className="btn-secondary px-3 py-1.5 text-sm"
                    to={`/settings/finances/accounts?edit=${encodeURIComponent(posting.account_id)}`}
                  >
                    BO konta
                  </Link>
                ) : null}
                {!isOpening ? (
                  <button
                    type="button"
                    className="btn-secondary px-3 py-1.5 text-sm"
                    disabled={isDeleting}
                    onClick={() => setAnnotationTarget(transaction.id)}
                  >
                    Opis i oznaczenia
                  </button>
                ) : null}
                {transaction.type === "expense" ? (
                  <button
                    type="button"
                    className="btn-secondary px-3 py-1.5 text-sm"
                    disabled={isDeleting}
                    onClick={() => setCategoryTarget(transaction.id)}
                  >
                    Zmień kategorie
                  </button>
                ) : null}
                {transaction.type === "expense" &&
                transaction.source === "manual" &&
                transaction.updated_at ? (
                  <button
                    type="button"
                    className="btn-secondary px-3 py-1.5 text-sm"
                    onClick={() => setDateTarget(transaction)}
                    disabled={isDeleting}
                  >
                    Koryguj daty
                  </button>
                ) : null}
                {onDetails && (
                  <IconButton
                    icon="details"
                    label={`Szczegóły: ${transaction.description}`}
                    tooltip="Szczegóły transakcji"
                    onClick={() => onDetails(transaction.id)}
                  />
                )}
                {!isOpening && (
                  <ActionDisclosure
                    label={`Więcej: ${transaction.description}`}
                    disabled={isDeleting}
                  >
                    {(close) => (
                      <>
                        <TransactionHistoryActions
                          transaction={historyTransaction}
                        />
                        <button
                          type="button"
                          className="btn-secondary px-3 py-1.5 text-sm"
                          onClick={() => {
                            close();
                            startEdit(transaction);
                          }}
                        >
                          Edytuj datę
                        </button>
                        <button
                          type="button"
                          className="btn-danger px-3 py-1.5 text-sm"
                          disabled={deleteMutation.isPending}
                          onClick={() => {
                            close();
                            if (deleteMutation.isError) deleteMutation.reset();
                            setDeleteTarget(transaction);
                          }}
                        >
                          Usuń transakcję
                        </button>
                      </>
                    )}
                  </ActionDisclosure>
                )}
              </div>
            )}
            {rowDeleteError ? (
              <p className="col-span-full w-full text-xs text-red-400">
                {rowDeleteError}
              </p>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function UnifiedTransactionActions({
  transaction,
  openingAccountId,
  deleting,
  onDetails,
  onEdit,
  onDelete,
}: {
  transaction: HistoryTransaction;
  openingAccountId?: string | null;
  deleting: boolean;
  onDetails?: (id: string) => void;
  onEdit: (id: string) => void;
  onDelete: () => void;
}) {
  const navigate = useNavigate();
  const opening = transaction.type === "opening_balance";
  const protectedOpening = "Bilans otwarcia zmienisz w ustawieniach konta.";
  const busy = deleting ? "Trwa usuwanie transakcji." : undefined;
  return (
    <ActionDisclosure
      label={`Więcej: ${transaction.description}`}
      className="transaction-history-actions"
    >
      {(close) => (
        <>
          <TransactionHistoryActions transaction={transaction} />
          <IconButton
            icon="details"
            label={`Szczegóły: ${transaction.description}`}
            tooltip="Szczegóły transakcji"
            unavailableReason={
              onDetails ? undefined : "Szczegóły są niedostępne."
            }
            onClick={() => {
              close();
              onDetails?.(transaction.id);
            }}
          />
          <IconButton
            icon="edit"
            label="Edytuj transakcję"
            unavailableReason={opening ? protectedOpening : busy}
            onClick={() => {
              close();
              onEdit(transaction.id);
            }}
          />
          <IconButton
            icon="account"
            label="Bilans otwarcia konta"
            unavailableReason={
              openingAccountId
                ? undefined
                : "Ta akcja dotyczy tylko bilansu otwarcia przypisanego do konta."
            }
            onClick={() => {
              close();
              if (openingAccountId)
                navigate(
                  `/settings/finances/accounts?edit=${encodeURIComponent(openingAccountId)}`,
                );
            }}
          />
          <IconButton
            icon="delete"
            label="Usuń transakcję"
            unavailableReason={opening ? protectedOpening : busy}
            onClick={() => {
              close();
              onDelete();
            }}
          />
        </>
      )}
    </ActionDisclosure>
  );
}
