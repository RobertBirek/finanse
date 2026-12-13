import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import api from "../lib/api";
import { type Account, type Category, type Transaction } from "./finance";
import {
  type ImportKind,
  type AutoPostSummary,
  type StatementAutoPostSettings,
  type ImportBatch,
  type ImportRowPage,
  type RecurringExpenseProposalResponse,
  type SettlementPreview,
  type SettlementIntent,
  type ExistingCandidate,
  type CommitResult,
  type RowFilters,
  type Keyed,
} from "./bankImportTypes";
import {
  root,
  path,
  headers,
  importQueryKey,
  useImportActor,
  guarded,
  useImportMutation,
} from "./bankImportSession";

export interface ImportHistoryPage {
  items: {
    id: string;
    created_at: string;
    archived_at: string | null;
    commit_state: ImportBatch["commit_state"];
    source_names: string[];
    unresolved_count: number;
  }[];
  total: number;
  offset: number;
  limit: number;
}

export function useImportHistory(kind: ImportKind, offset: number) {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, "history", kind, offset),
    enabled: !!actor.ownerId,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<ImportHistoryPage>(`${root}/history`, {
              params: { kind, offset, limit: 25 },
              signal,
            })
          ).data,
      ),
  });
}

export function useImportAccounts() {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, "mapping", "accounts"),
    enabled: !!actor.ownerId,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (await api.get<Account[]>("/finance/accounts", { signal })).data,
      ),
  });
}
export function useImportCategories() {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, "mapping", "categories"),
    enabled: !!actor.ownerId,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (await api.get<Category[]>("/finance/categories", { signal })).data,
      ),
  });
}
export function useStatementAutoPostSettings() {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, "auto-post-settings"),
    enabled: !!actor.ownerId,
    retry: false,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<StatementAutoPostSettings>(
              `${root}/auto-post-settings`,
              { signal },
            )
          ).data,
      ),
  });
}
export function useSaveStatementAutoPostSettings() {
  return useImportMutation(
    async (input: StatementAutoPostSettings) =>
      (
        await api.put<StatementAutoPostSettings>(
          `${root}/auto-post-settings`,
          input,
        )
      ).data,
  );
}
export function useQueueStatementAutoPost() {
  return useImportMutation(
    async (input: {
      batchId: string;
      sourceId: string;
      revisionId: string;
      accountId: string | null;
    }) =>
      (
        await api.post<AutoPostSummary>(
          `${path(input.batchId)}/sources/${encodeURIComponent(input.sourceId)}/auto-post`,
          { revision_id: input.revisionId, account_id: input.accountId },
        )
      ).data,
  );
}
export function useImport(batchId: string | null) {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, batchId),
    enabled: !!actor.ownerId && !!batchId,
    retry: false,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (await api.get<ImportBatch>(path(batchId!), { signal })).data,
      ),
    refetchInterval: (query) =>
      query.state.data?.sources.some(
        (source) =>
          source.auto_post?.state === "queued" ||
          ["queued", "processing"].includes(source.processing_state),
      )
        ? 3000
        : false,
  });
}

export function useReadSettlement(batchId: string) {
  const actor = useImportActor();
  return useMutation({
    retry: false,
    mutationFn: (accountId: string) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<SettlementPreview>(`${path(batchId)}/settlement`, {
              params: { account_id: accountId },
            })
          ).data,
      ),
  });
}

export function useLinkCardPlan(batchId: string) {
  return useImportMutation(
    async (data: {
      row_id: string;
      plan_id: string;
      account_id: string;
      expected_version: number;
    }) =>
      (
        await api.post<ImportBatch>(
          `${path(batchId)}/settlement/card-plan`,
          data,
        )
      ).data,
  );
}

export function useConfirmSettlement(batchId: string) {
  return useImportMutation(
    async (input: Keyed & { data: SettlementIntent }) =>
      (
        await api.post<CommitResult>(
          `${path(batchId)}/settlement`,
          input.data,
          { headers: headers(input) },
        )
      ).data,
    true,
  );
}
export function useImportRows(
  batchId: string | null,
  filters: RowFilters = {},
  publication: string | number = "",
) {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, batchId, "rows", filters, publication),
    enabled: !!actor.ownerId && !!batchId,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<ImportRowPage>(`${path(batchId!)}/rows`, {
              params: filters,
              signal,
            })
          ).data,
      ),
  });
}
export interface SubscriptionReview {
  account_id: string;
  merchant: string;
  currency: string;
  possible_billing_currency: string | null;
  charges: Array<{ day: string; amount: number; statement: boolean }>;
  expected: string;
  status: "expected" | "not_seen" | "ambiguous";
  schedule: string | null;
  multiple_schedules: boolean;
}

interface DiscoveredExpensePage {
  subscriptions: SubscriptionReview[];
  items: Array<{
    account_id: string;
    batch_id: string;
    row_id: string;
    transaction_id: string;
    import_evidence_id: string;
    analysis: RecurringExpenseProposalResponse;
  }>;
  next_offset: number | null;
}

export function useDiscoveredExpenses() {
  const actor = useImportActor();
  return useInfiniteQuery({
    queryKey: [
      "finance",
      "cashflow",
      "recurring-discovery",
      actor.ownerId,
      actor.generation,
    ],
    enabled: !!actor.ownerId,
    initialPageParam: 0,
    getNextPageParam: (last: DiscoveredExpensePage) => last.next_offset,
    queryFn: ({ pageParam, signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<DiscoveredExpensePage>(
              `${root}/recurring-expense-proposals`,
              {
                params: { offset: pageParam },
                signal,
              },
            )
          ).data,
      ),
  });
}

export function useRecurringExpenseProposal() {
  const actor = useImportActor();
  return useMutation({
    retry: false,
    mutationFn: (input: {
      batchId: string;
      rowId: string;
      accountId: string;
    }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<RecurringExpenseProposalResponse>(
              `${path(input.batchId)}/rows/${encodeURIComponent(input.rowId)}/recurring-expense-proposal`,
              { params: { account_id: input.accountId } },
            )
          ).data,
      ),
  });
}
export function useImportCandidates(batchId: string, rowId: string | null) {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, batchId, "candidates", rowId),
    enabled: !!actor.ownerId && !!rowId,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<ExistingCandidate[]>(
              `${path(batchId)}/rows/${encodeURIComponent(rowId!)}/candidates`,
              { signal },
            )
          ).data,
      ),
  });
}

export function useImportExistingTransaction(
  batchId: string,
  transactionId: string | null,
) {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(
      actor,
      batchId,
      "existing-transaction",
      transactionId,
    ),
    enabled: !!actor.ownerId && !!transactionId,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<Transaction>(
              `/finance/transactions/${encodeURIComponent(transactionId!)}`,
              { signal },
            )
          ).data,
      ),
  });
}
