import type { Transaction } from "../../api/finance";

export function importEvidenceAccountId(
  transaction: Transaction,
): string | null {
  if (!transaction.import_posting_id) return null;
  return (
    transaction.postings.find(
      (posting) =>
        posting.id === transaction.import_posting_id &&
        posting.account_id !== null,
    )?.account_id ?? null
  );
}
