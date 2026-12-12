import { isAxiosError } from "axios";
import { useRef } from "react";
import {
  keepPreviousData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import api from "../lib/api";
import { useAuthStore } from "../stores/authStore";
import type { AssignmentOrigin } from "./categorization";
import type { CardConfig, CardSettings } from "./creditCards";
import type {
  OpeningBalanceInput,
  OpeningBalanceView,
} from "./openingBalances";

export interface Account {
  opening_balance?: OpeningBalanceView | null;
  credit_card?: CardSettings | null;
  color?: string | null;
  id: string;
  name: string;
  type: string;
  currency: string;
  /** Server-derived: never infer editability from a zero balance. */
  can_change_currency?: boolean;
  is_active: boolean;
  is_budget_account: boolean;
  balance_pln: number;
  opened_at: string;
  closed_at: string | null;
  /** Original-currency balance supplied by the ledger; balance_pln remains book value. */
  balance_source?: number;
  bank_name?: string | null;
  account_holder?: string | null;
  iban?: string | null;
  bic?: string | null;
  notes?: string | null;
}

export interface Category {
  color?: string | null;
  id: string;
  name: string;
  parent_id: string | null;
  type: "income" | "expense" | "transfer";
  is_active: boolean;
}

export interface AccountUpdateInput {
  credit_card?: CardConfig;
  color?: string | null;
  name?: string;
  currency?: string;
  type?: string;
  is_active?: boolean;
  is_budget_account?: boolean;
  closed_at?: string | null;
  bank_name?: string | null;
  account_holder?: string | null;
  iban?: string | null;
  bic?: string | null;
  notes?: string | null;
}

export interface CategoryUpdateInput {
  color?: string | null;
  name?: string;
  parent_id?: string | null;
  type?: "income" | "expense" | "transfer";
  is_active?: boolean;
}

export interface Posting {
  id: string;
  transaction_id: string;
  account_id: string | null;
  category_id: string | null;
  source_amount: number;
  source_currency: string;
  base_amount_pln: number;
  fx_rate: number;
  fx_rate_source?: string;
  is_budget_impact: boolean;
  direction: "debit" | "credit";
}

export interface ExchangeInput {
  from_account_id: string;
  to_account_id: string;
  from_amount: number;
  fx_rate?: number | null;
  transaction_date?: string;
  description: string;
}

export interface PostingInput {
  account_id: string | null;
  category_id: string | null;
  source_amount: number;
  source_currency: string;
  base_amount_pln: number;
  fx_rate: number;
  fx_rate_source: string;
  direction: "debit" | "credit";
}

export interface Transaction {
  matched_category_amount_pln?: number | null;
  annotations?:
    import("./transactionAnnotations").TransactionAnnotations | null;
  effective_description?: string;
  assignment_origin?: AssignmentOrigin | null;
  id: string;
  transaction_date: string;
  description: string;
  type: "income" | "expense" | "transfer" | "exchange" | "opening_balance";
  is_pending: boolean;
  project_id: string | null;
  source: string;
  import_batch_id?: string | null;
  import_row_id?: string | null;
  import_posting_id?: string | null;
  import_evidence_id?: string | null;
  postings: Posting[];
  updated_at?: string;
  date_metadata?: TransactionDateMetadata | null;
}

export type TransactionResponse = Transaction;

export type TransactionLedgerInput =
  | {
      kind: "transaction";
      data:
        | ManualFxTransactionInput
        | {
            transaction_date?: string;
            purchase_date?: string;
            booking_date?: string;
            description: string;
            type: string;
            is_pending?: boolean;
            source?: string;
            project_id?: string;
            postings: PostingInput[];
          };
    }
  | { kind: "manual_fx"; data: ManualFxTransactionInput }
  | { kind: "exchange"; data: ExchangeInput }
  | { kind: "refund"; data: ExpenseRefundInput };

export interface TransactionEditorResponse {
  transaction: TransactionResponse;
  ledger_editable: boolean;
  ledger_lock_reason: string | null;
}

export interface TransactionEditorUpdate {
  id: string;
  expected_updated_at: string;
  expected_date_version?: number;
  ledger?: TransactionLedgerInput;
  annotations?: import("./transactionAnnotations").TransactionAnnotationsInput;
}

export interface TransactionDateMetadata {
  purchase_date: string | null;
  booking_date: string | null;
  purchase_date_source: "manual" | "bank" | "document" | "import" | null;
  booking_date_source: "manual" | "bank" | "document" | "import" | null;
  version: number;
}

export interface TransactionDatesInput {
  id: string;
  purchase_date: string | null;
  booking_date: string;
  expected_version: number;
  expected_updated_at: string;
}

export interface FinancialSummary {
  balance_all_pln?: number;
  balance_budget_pln?: number;
  accounts: Array<{
    id: string;
    name: string;
    balance_pln: number;
    currency: string;
  }>;
  income_total_pln: number;
  expense_total_pln: number;
  net_total_pln: number;
  month: number;
  year: number;
}

export interface FinancialPeriod {
  month?: number;
  year?: number;
}

export interface CategorySpend {
  category_id: string;
  name: string;
  parent_id: string | null;
  total_pln: number;
}

export interface CategorySummary {
  month: number;
  year: number;
  groups: CategorySpend[];
  categories: CategorySpend[];
  tree?: CategorySummaryNode[];
}

export interface CategorySummaryNode extends CategorySpend {
  is_active: boolean;
  direct_total_pln: number;
  children: CategorySummaryNode[];
}

export interface CategoryGroup extends CategorySpend {
  children: CategorySpend[];
}

export interface CategoryBudget {
  id: string;
  category_id: string;
  amount_pln: number;
}

export interface BudgetStatusItem {
  category_id: string;
  name: string;
  parent_id: string | null;
  budget_amount_pln: number;
  spent_pln: number;
  remaining_pln: number;
}

export interface BudgetStatusResponse {
  history_available?: boolean;
  month: number;
  year: number;
  items: BudgetStatusItem[];
  total_budget_pln?: number;
  total_spent_pln?: number;
  remaining_pln?: number;
}

export interface ScheduledFinanceItem {
  id: string;
  name: string;
  type: "income" | "expense";
  account_id: string;
  category_id: string;
  currency: string;
  cadence: "monthly" | "annual";
  due_month: number | null;
  due_day: number;
  amount_method: "fixed" | "last_actual";
  fixed_amount_pln: number | null;
  is_active: boolean;
}

export interface FinanceSettings {
  payday_day: number;
  payday_account_id: string | null;
  forecast_horizon_days: number;
  overdue_grace_days: number;
}

export interface FinanceSettingsUpdate {
  payday_day?: number;
  payday_account_id?: string | null;
  forecast_horizon_days?: number;
  overdue_grace_days?: number;
}

export interface ScheduledFinanceItemInput {
  name: string;
  type: "income" | "expense";
  account_id: string;
  category_id: string;
  currency: string;
  cadence: "monthly" | "annual";
  due_month: number | null;
  due_day: number;
  amount_method: "fixed" | "last_actual";
  fixed_amount_pln: number | null;
}

export interface ConditionalRecurringObligation {
  id: string;
  name: string;
  condition_key: string;
  condition_state: "unknown" | "satisfied" | "not_satisfied";
  cadence: "monthly" | "annual";
  due_month: number | null;
  due_day: number;
  primary_account_id: string;
  primary_amount_minor: number;
  primary_currency: "PLN" | "EUR" | "USD";
  fallback_account_id: string;
  fallback_amount_minor: number | null;
  fallback_currency: "PLN" | "EUR" | "USD";
  is_active: boolean;
}

export type ConditionalRecurringObligationInput = Omit<
  ConditionalRecurringObligation,
  "id" | "is_active"
>;

export type ConditionalRecurringObligationFromImportInput =
  ConditionalRecurringObligationInput & {
    import_evidence_id: string;
    existing_obligation_ids: string[];
    existing_obligation_snapshot: string | null;
  };

export interface ScheduledFinanceConfirmation {
  transaction: Transaction;
}

export type CashflowStatus =
  | "due"
  | "overdue"
  | "overdue_uncertain"
  | "matched_actual"
  | "amount_unknown"
  | "match_uncertain"
  | "condition_unresolved"
  | "native_currency_forecast_unsupported"
  | "fallback_amount_unknown";

type CashflowSuggestionCommon = {
  name: string;
  type: "income" | "expense";
  due_date: string | null;
  amount_pln: number | null;
  amount_minor?: number | null;
  currency?: string;
  status: CashflowStatus;
  included_in_forecast: boolean;
  actual_transaction_id: string | null;
  resolution?: "linked" | "not_performed" | null;
  source_key: string;
  exclusion_reasons: string[];
};
export type CashflowSuggestion =
  | (CashflowSuggestionCommon & {
      source: "recurring";
      scheduled_item_id: string;
      financial_document_id: null;
    })
  | (CashflowSuggestionCommon & {
      source: "financial_document";
      scheduled_item_id: null;
      financial_document_id: string;
    })
  | (CashflowSuggestionCommon & {
      source: "conditional_recurring_obligation";
      scheduled_item_id: null;
      financial_document_id: null;
      conditional_recurring_obligation_id: string;
    });

export interface CashflowBudgetSummary {
  total_budget_pln: number;
  total_spent_pln: number;
  remaining_pln: number;
}

export type CashflowDay = { date: string; projected_balance_pln: number };

export interface CashflowForecast {
  last_payday: string;
  next_payday: string;
  opening_balance_pln: number;
  projected_balance_before_next_payday_pln: number | null;
  safe_daily_limit_pln: number | null;
  lowest_balance_pln: number;
  lowest_balance_before_payday?: CashflowDay;
  days: CashflowDay[];
  suggestions: CashflowSuggestion[];
  budgets: CashflowBudgetSummary;
  has_excluded_obligations?: boolean;
  has_excluded_obligations_before_payday?: boolean;
  excluded_obligation_reasons?: string[];
}

export function cashflowStatusLabel(status: CashflowStatus) {
  const labels: Record<CashflowStatus, string> = {
    due: "Zaplanowane",
    overdue: "Po terminie",
    overdue_uncertain: "Po terminie - kwota niepewna",
    matched_actual: "Zaksięgowane",
    amount_unknown: "Brak ostatniej kwoty",
    match_uncertain: "Niejednoznaczne dopasowanie płatności",
    condition_unresolved: "Warunek płatności nie jest rozstrzygnięty",
    native_currency_forecast_unsupported:
      "Kwota w walucie obcej poza prognozą PLN",
    fallback_amount_unknown: "Kwota zapasowa jest nieznana",
  };
  return labels[status];
}

export function splitAccounts(accounts: Account[]) {
  return {
    budget: accounts.filter((account) => account.is_budget_account),
    informational: accounts.filter((account) => !account.is_budget_account),
  };
}

export function budgetProgress(
  budgetAmount: number,
  spent: number,
): { percent: number; over: boolean } {
  if (budgetAmount <= 0) {
    return { percent: 0, over: false };
  }
  const raw = Math.round((spent / budgetAmount) * 1000) / 10;
  const percent = Math.max(0, Math.min(100, raw));
  return { percent, over: spent > budgetAmount };
}

export function buildCategoryTree(summary: CategorySummary): CategoryGroup[] {
  const groupsById = new Set(summary.groups.map((group) => group.category_id));
  const childrenByGroup = new Map<string, CategorySpend[]>();

  for (const category of summary.categories) {
    if (category.parent_id === null) continue;
    const children = childrenByGroup.get(category.parent_id) ?? [];
    children.push(category);
    childrenByGroup.set(category.parent_id, children);
  }

  return [
    ...summary.groups.map((group) => ({
      ...group,
      children: childrenByGroup.get(group.category_id) ?? [],
    })),
    ...summary.categories
      .filter(
        (category) =>
          category.parent_id === null && !groupsById.has(category.category_id),
      )
      .map((category) => ({ ...category, children: [] })),
  ];
}

export function parsePlnToGrosze(
  raw: string,
  allowZero = false,
): number | null {
  const normalized = raw.replace(/\s/g, "").replace(",", ".");
  if (!/^\d+(?:\.\d{1,2})?$/.test(normalized)) return null;

  const [whole, fractional = ""] = normalized.split(".");
  const grosze = Number(whole) * 100 + Number(fractional.padEnd(2, "0"));

  return Number.isSafeInteger(grosze) && (allowZero ? grosze >= 0 : grosze > 0)
    ? grosze
    : null;
}

export function buildTransactionPostings(
  input:
    | {
        type: "income" | "expense";
        accountId: string;
        categoryId: string;
        amountPlng: number;
      }
    | {
        type: "transfer";
        fromAccountId: string;
        toAccountId: string;
        amountPlng: number;
      },
): PostingInput[] {
  const base = {
    source_amount: input.amountPlng,
    source_currency: "PLN",
    base_amount_pln: input.amountPlng,
    fx_rate: 1,
    fx_rate_source: "manual",
  };

  if (input.type === "transfer") {
    return [
      {
        ...base,
        account_id: input.fromAccountId,
        category_id: null,
        direction: "debit",
      },
      {
        ...base,
        account_id: input.toAccountId,
        category_id: null,
        direction: "credit",
      },
    ];
  }

  const accountCredited = input.type === "income";
  return [
    {
      ...base,
      account_id: input.accountId,
      category_id: null,
      direction: accountCredited ? "credit" : "debit",
    },
    {
      ...base,
      account_id: null,
      category_id: input.categoryId,
      direction: accountCredited ? "debit" : "credit",
    },
  ];
}

export function canConfirmSuggestion(
  suggestion: Pick<CashflowSuggestion, "status" | "amount_pln" | "due_date">,
  todayIso: string,
): boolean {
  return (
    suggestion.due_date !== null &&
    (suggestion.status === "due" || suggestion.status === "overdue") &&
    suggestion.amount_pln !== null &&
    suggestion.amount_pln > 0 &&
    suggestion.due_date <= todayIso
  );
}

function invalidateCashflowMutationQueries(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: ["finance", "credit-card"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "credit-cards"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "budget-status"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "cashflow"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "accounts"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "transactions"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "summary"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "category-summary"] });
  queryClient.invalidateQueries({
    queryKey: ["finance", "monthly-comparison"],
  });
}

function normalizeScheduledFinanceItemInput(
  item: ScheduledFinanceItemInput,
): ScheduledFinanceItemInput {
  return item.amount_method === "last_actual"
    ? { ...item, fixed_amount_pln: null }
    : item;
}

export function useBalanceReconciliation() {
  return useMutation({
    mutationFn: async ({
      account,
      ...data
    }: {
      account: string;
      day: string;
      statement_minor: string;
    }) =>
      (
        await api.post<{
          day: string;
          currency: string;
          ledger_minor: string;
          statement_minor: string;
          difference_minor: string;
        }>(`/finance/accounts/${account}/balance-reconciliation`, data)
      ).data,
  });
}

export interface SavedBalanceReconciliation {
  id: string;
  day: string;
  currency: string;
  ledger_minor: string;
  statement_minor: string;
  difference_minor: string;
  created_at: string;
  stale: boolean;
}

export function useReconciliationHistory(account: string) {
  return useQuery({
    queryKey: ["finance", "reconciliation-history", account],
    enabled: Boolean(account),
    queryFn: async () =>
      (
        await api.get<SavedBalanceReconciliation[]>(
          `/finance/accounts/${account}/balance-reconciliation/history`,
        )
      ).data,
  });
}

export function useSaveReconciliation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      account,
      ...data
    }: {
      account: string;
      day: string;
      statement_minor: string;
    }) =>
      (
        await api.post<SavedBalanceReconciliation>(
          `/finance/accounts/${account}/balance-reconciliation/history`,
          data,
        )
      ).data,
    onSuccess: (_record, variables) =>
      queryClient.invalidateQueries({
        queryKey: ["finance", "reconciliation-history", variables.account],
      }),
  });
}

export function useAccounts() {
  return useQuery({
    queryKey: ["finance", "accounts"],
    queryFn: async () => {
      const { data } = await api.get<Account[]>("/finance/accounts");
      return data;
    },
  });
}

export function useAccount(id: string | null) {
  return useQuery({
    queryKey: ["finance", "accounts", id],
    queryFn: async () => {
      const { data } = await api.get<Account>(`/finance/accounts/${id}`);
      return data;
    },
    enabled: !!id,
  });
}

export function useCreateAccount() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (account: {
      opening_balance?: OpeningBalanceInput;
      credit_card?: CardConfig;
      color?: string | null;
      name: string;
      type: string;
      currency?: string;
      is_budget_account?: boolean;
      bank_name?: string | null;
      account_holder?: string | null;
      iban?: string | null;
      bic?: string | null;
      notes?: string | null;
    }) => {
      const { data } = await api.post<Account>("/finance/accounts", account);
      return data;
    },
    onSuccess: () => invalidateAccountMutationQueries(queryClient),
  });
}

function invalidateAccountMutationQueries(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: ["finance", "accounts"] });
  invalidateFinanceLedger(queryClient);
}

export function useUpdateAccount() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      ...update
    }: AccountUpdateInput & { id: string }) => {
      const { data } = await api.patch<Account>(
        `/finance/accounts/${id}`,
        update,
      );
      return data;
    },
    onSuccess: () => invalidateAccountMutationQueries(queryClient),
  });
}

export function useDeleteAccount() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/finance/accounts/${id}`);
    },
    onSuccess: () => invalidateAccountMutationQueries(queryClient),
  });
}

export function useCategories() {
  const ownerId = useAuthStore((state) => state.user?.id);
  const sessionVersion = useAuthStore((state) => state.sessionVersion);
  return useQuery({
    queryKey: ["finance", "categories", ownerId, sessionVersion],
    queryFn: async () => {
      const { data } = await api.get<Category[]>("/finance/categories");
      return data;
    },
  });
}

function invalidateCategoryMutationQueries(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: ["finance", "categories"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "receipt-items"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "receipt-payment"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "category-summary"] });
  queryClient.invalidateQueries({
    queryKey: ["finance", "monthly-comparison"],
  });
  invalidateFinanceLedger(queryClient);
}

export function useCreateCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (category: {
      color?: string | null;
      name: string;
      parent_id?: string | null;
      type: string;
    }) => {
      const { data } = await api.post<Category>(
        "/finance/categories",
        category,
      );
      return data;
    },
    onSuccess: () => invalidateCategoryMutationQueries(queryClient),
  });
}

export function useUpdateCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      ...update
    }: CategoryUpdateInput & { id: string }) => {
      const { data } = await api.patch<Category>(
        `/finance/categories/${id}`,
        update,
      );
      return data;
    },
    onSuccess: () => invalidateCategoryMutationQueries(queryClient),
  });
}

export function useDeleteCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/finance/categories/${id}`);
    },
    onSuccess: () => invalidateCategoryMutationQueries(queryClient),
  });
}

export function useTransactions(params?: {
  account_id?: string;
  limit?: number;
}) {
  return useQuery({
    queryKey: ["finance", "transactions", params],
    queryFn: async () => {
      const { data } = await api.get<Transaction[]>("/finance/transactions", {
        params,
      });
      return data;
    },
  });
}

export interface TransactionSearchParams {
  q?: string;
  account_id?: string;
  category_id?: string;
  date_from?: string;
  date_to?: string;
  date_basis?: "booking" | "purchase";
  currency?: string;
  type?: string;
  min_amount_pln?: number;
  max_amount_pln?: number;
  include_descendants?: boolean;
  budget_accounts_only?: boolean;
  limit: number;
  offset: number;
}

export interface TransactionSearchPage {
  items: Transaction[];
  total: number;
  limit: number;
  offset: number;
}

export function useTransactionSearch(
  params: TransactionSearchParams,
  enabled = true,
) {
  return useQuery({
    queryKey: ["finance", "transactions", "search", params],
    queryFn: async ({ signal }) => {
      const { data } = await api.get<TransactionSearchPage>(
        "/finance/transactions/search",
        { params, signal },
      );
      return data;
    },
    enabled,
  });
}

export function useTransaction(id: string | null) {
  return useQuery({
    queryKey: ["finance", "transactions", "detail", id],
    queryFn: async ({ signal }) => {
      const { data } = await api.get<Transaction>(
        `/finance/transactions/${id}`,
        { signal },
      );
      return data;
    },
    enabled: !!id,
  });
}

export function useTransactionEditor(id: string | null) {
  const session = useAuthStore((state) => state.sessionVersion);
  const user = useAuthStore((state) => state.user);
  return useQuery({
    queryKey: ["finance", "transactions", "editor", session, id],
    enabled: !!id && !!user,
    refetchOnMount: "always",
    queryFn: async ({ signal }) =>
      (
        await api.get<TransactionEditorResponse>(
          `/finance/transactions/${id}/editor`,
          { signal },
        )
      ).data,
  });
}

export function useAccountTransactions(
  accountId: string | null,
  params?: { limit?: number },
) {
  return useQuery({
    queryKey: ["finance", "accounts", accountId, "transactions", params],
    queryFn: async () => {
      const { data } = await api.get<Transaction[]>(
        `/finance/accounts/${accountId}/transactions`,
        { params },
      );
      return data;
    },
    enabled: !!accountId,
  });
}

export function invalidateFinanceLedger(queryClient: QueryClient) {
  queryClient.invalidateQueries({
    queryKey: ["finance", "reconciliation-history"],
  });
  queryClient.invalidateQueries({ queryKey: ["finance", "credit-card"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "credit-cards"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "transactions"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "accounts"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "summary"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "category-summary"] });
  queryClient.invalidateQueries({
    queryKey: ["finance", "monthly-comparison"],
  });
  queryClient.invalidateQueries({ queryKey: ["finance", "budget-status"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "cashflow"] });
}

function useManualTransactionPost(path: string) {
  const pending = useRef(new Map<string, string>());
  return async (payload: object) => {
    const identity = JSON.stringify([
      useAuthStore.getState().sessionVersion,
      payload,
    ]);
    const key = pending.current.get(identity) ?? crypto.randomUUID();
    pending.current.set(identity, key);
    try {
      const { data } = await api.post<Transaction>(path, payload, {
        headers: { "Idempotency-Key": key },
      });
      pending.current.delete(identity);
      return data;
    } catch (error) {
      const status = isAxiosError(error) ? error.response?.status : undefined;
      if (status && status < 500 && status !== 408)
        pending.current.delete(identity);
      throw error;
    }
  };
}

export function useTransactionFxQuote(
  currency: "EUR" | "USD" | null,
  day: string,
) {
  return useQuery({
    queryKey: ["finance", "manual-fx-quote", currency, day],
    enabled: currency !== null && day !== "",
    retry: false,
    staleTime: 60_000,
    queryFn: async ({ signal }) =>
      (
        await api.get<{
          rate: string;
          effective_date: string;
          source: string;
        } | null>("/finance/fx-rates/quote", {
          params: { currency, day },
          signal,
        })
      ).data,
  });
}

export interface ManualFxTransactionInput {
  type: "expense" | "income";
  description: string;
  account_id: string;
  category_id: string;
  amount_minor: number;
  currency: "EUR" | "USD";
  fx_rate: string;
  fx_rate_source?: "nbp";
  transaction_date?: string;
  purchase_date?: string;
  booking_date?: string;
}

export function useCreateTransaction() {
  const post = useManualTransactionPost("/finance/transactions");
  const queryClient = useQueryClient();
  return useMutation({
    onMutate: () => ({ session: useAuthStore.getState().sessionVersion }),
    mutationFn: async (
      tx:
        | ManualFxTransactionInput
        | {
            transaction_date?: string;
            purchase_date?: string;
            booking_date?: string;
            description: string;
            type: string;
            is_pending?: boolean;
            project_id?: string;
            postings: PostingInput[];
          },
    ) => {
      return post(tx);
    },
    onSuccess: (_data, _variables, context) => {
      if (context?.session !== useAuthStore.getState().sessionVersion) return;
      invalidateFinanceLedger(queryClient);
      queryClient.invalidateQueries({ queryKey: ["finance", "rule-events"] });
      queryClient.invalidateQueries({
        queryKey: ["finance", "suggestion-activity"],
      });
    },
  });
}

export interface ExpenseRefundInput {
  account_id: string;
  category_id: string;
  amount_minor: number;
  transaction_date: string;
  description: string;
}

export function useCreateExpenseRefund() {
  const post = useManualTransactionPost("/finance/transactions/expense-refund");
  const queryClient = useQueryClient();
  return useMutation({
    onMutate: () => ({ session: useAuthStore.getState().sessionVersion }),
    mutationFn: (input: ExpenseRefundInput) => post(input),
    onSuccess: (_data, _variables, context) => {
      if (context?.session !== useAuthStore.getState().sessionVersion) return;
      invalidateFinanceLedger(queryClient);
    },
  });
}

export function useCreateExchange() {
  const post = useManualTransactionPost("/finance/transactions/exchange");
  const queryClient = useQueryClient();
  return useMutation({
    onMutate: () => ({ session: useAuthStore.getState().sessionVersion }),
    mutationFn: async (input: ExchangeInput) => {
      const { fx_rate, transaction_date, ...rest } = input;
      const payload = {
        ...rest,
        ...(fx_rate != null ? { fx_rate } : {}),
        ...(transaction_date !== undefined ? { transaction_date } : {}),
      };
      return post(payload);
    },
    onSuccess: (_data, _variables, context) => {
      if (context?.session === useAuthStore.getState().sessionVersion)
        invalidateFinanceLedger(queryClient);
    },
  });
}

export function useUpdateTransaction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      transaction_date,
      description,
    }: {
      id: string;
      transaction_date?: string;
      description?: string;
    }) => {
      const { data } = await api.patch<Transaction>(
        `/finance/transactions/${id}`,
        { transaction_date, description },
      );
      return data;
    },
    onSuccess: () => invalidateFinanceLedger(queryClient),
  });
}

export function useUpdateTransactionEditor() {
  const queryClient = useQueryClient();
  const pending = useRef(new Map<string, string>());
  return useMutation({
    mutationKey: ["finance", "transaction-editor"],
    retry: false,
    onMutate: () => ({ session: useAuthStore.getState().sessionVersion }),
    mutationFn: async ({ id, ...body }: TransactionEditorUpdate) => {
      const identity = JSON.stringify([
        useAuthStore.getState().sessionVersion,
        id,
        body,
      ]);
      const key = pending.current.get(identity) ?? crypto.randomUUID();
      pending.current.set(identity, key);
      try {
        const { data } = await api.put<TransactionEditorResponse>(
          `/finance/transactions/${id}/editor`,
          body,
          { headers: { "Idempotency-Key": key } },
        );
        pending.current.delete(identity);
        return data;
      } catch (error) {
        const status = isAxiosError(error) ? error.response?.status : undefined;
        if (status && status < 500 && status !== 408)
          pending.current.delete(identity);
        throw error;
      }
    },
    onSuccess: (data, variables, context) => {
      if (context?.session !== useAuthStore.getState().sessionVersion) return;
      invalidateFinanceLedger(queryClient);
      queryClient.setQueryData(
        ["finance", "transactions", "editor", context.session, variables.id],
        data,
      );
      queryClient.invalidateQueries({
        queryKey: ["finance", "transactions", "editor"],
      });
      queryClient.invalidateQueries({ queryKey: ["finance", "annotations"] });
      queryClient.invalidateQueries({
        queryKey: ["finance", "annotation-tags"],
      });
    },
  });
}

export function useUpdateTransactionDates() {
  const queryClient = useQueryClient();
  return useMutation({
    onMutate: () => ({ session: useAuthStore.getState().sessionVersion }),
    mutationFn: async ({ id, ...data }: TransactionDatesInput) =>
      (await api.patch<Transaction>(`/finance/transactions/${id}/dates`, data))
        .data,
    onSuccess: (_data, _variables, context) => {
      if (context?.session === useAuthStore.getState().sessionVersion)
        invalidateFinanceLedger(queryClient);
    },
  });
}

export function useDeleteTransaction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/finance/transactions/${id}`);
    },
    onSuccess: () => invalidateFinanceLedger(queryClient),
  });
}

export function useFinancialSummary(period?: FinancialPeriod) {
  const now = new Date();
  const m = period?.month ?? now.getMonth() + 1;
  const y = period?.year ?? now.getFullYear();

  return useQuery({
    queryKey: ["finance", "summary", { month: m, year: y }],
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const { data } = await api.get<FinancialSummary>("/finance/summary", {
        params: { month: m, year: y },
      });
      return data;
    },
  });
}

export function useCategorySummary(period?: FinancialPeriod) {
  const now = new Date();
  const m = period?.month ?? now.getMonth() + 1;
  const y = period?.year ?? now.getFullYear();

  return useQuery({
    queryKey: ["finance", "category-summary", { month: m, year: y }],
    queryFn: async () => {
      const { data } = await api.get<CategorySummary>(
        "/finance/category-summary",
        { params: { month: m, year: y } },
      );
      return data;
    },
  });
}

function invalidateBudgetMutationQueries(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: ["finance", "budgets"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "budget-status"] });
  queryClient.invalidateQueries({ queryKey: ["finance", "category-summary"] });
  queryClient.invalidateQueries({
    queryKey: ["finance", "monthly-comparison"],
  });
  queryClient.invalidateQueries({ queryKey: ["finance", "cashflow"] });
}

export function useBudgets(enabled = true, effectiveMonth?: string) {
  return useQuery({
    enabled,
    queryKey: ["finance", "budgets", effectiveMonth],
    queryFn: async () => {
      const { data } = await api.get<CategoryBudget[]>("/finance/budgets", {
        params: { effective_month: effectiveMonth },
      });
      return data;
    },
  });
}

export function useCreateBudget() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (budget: {
      category_id: string;
      amount_pln: number;
      effective_month?: string;
    }) => {
      const { data } = await api.post<CategoryBudget>(
        "/finance/budgets",
        budget,
      );
      return data;
    },
    onSuccess: () => invalidateBudgetMutationQueries(queryClient),
  });
}

export function useUpdateBudget() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      amount_pln,
      effective_month,
    }: {
      id: string;
      amount_pln: number;
      effective_month?: string;
    }) => {
      const { data } = await api.patch<CategoryBudget>(
        `/finance/budgets/${id}`,
        { amount_pln, effective_month },
      );
      return data;
    },
    onSuccess: () => invalidateBudgetMutationQueries(queryClient),
  });
}

export function useDeleteBudget() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      effective_month,
    }: {
      id: string;
      effective_month?: string;
    }) => {
      await api.delete(`/finance/budgets/${id}`, {
        params: { effective_month },
      });
    },
    onSuccess: () => invalidateBudgetMutationQueries(queryClient),
  });
}

export function useBudgetStatus(period?: FinancialPeriod) {
  const now = new Date();
  const m = period?.month ?? now.getMonth() + 1;
  const y = period?.year ?? now.getFullYear();

  return useQuery({
    queryKey: ["finance", "budget-status", { month: m, year: y }],
    queryFn: async () => {
      const { data } = await api.get<BudgetStatusResponse>(
        "/finance/budget-status",
        { params: { month: m, year: y } },
      );
      return data;
    },
  });
}

export function useCashflowForecast() {
  return useQuery({
    queryKey: ["finance", "cashflow", "forecast"],
    queryFn: async () => {
      const { data } = await api.get<CashflowForecast>(
        "/finance/cashflow/forecast",
      );
      return data;
    },
  });
}

export function useCashflowSettings() {
  return useQuery({
    queryKey: ["finance", "cashflow", "settings"],
    queryFn: async () => {
      const { data } = await api.get<FinanceSettings>(
        "/finance/cashflow/settings",
      );
      return data;
    },
  });
}

export function useUpdateCashflowSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (settings: FinanceSettingsUpdate) => {
      const { data } = await api.patch<FinanceSettings>(
        "/finance/cashflow/settings",
        settings,
      );
      return data;
    },
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useScheduledFinanceItems() {
  return useQuery({
    queryKey: ["finance", "cashflow", "items"],
    queryFn: async () => {
      const { data } = await api.get<ScheduledFinanceItem[]>(
        "/finance/cashflow/items",
      );
      return data;
    },
  });
}

export function useConditionalRecurringObligations() {
  return useQuery({
    queryKey: ["finance", "cashflow", "conditional-obligations"],
    queryFn: async () =>
      (
        await api.get<ConditionalRecurringObligation[]>(
          "/finance/cashflow/conditional-obligations",
        )
      ).data,
  });
}

export function useCreateConditionalRecurringObligation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: ConditionalRecurringObligationInput) =>
      (
        await api.post<ConditionalRecurringObligation>(
          "/finance/cashflow/conditional-obligations",
          input,
        )
      ).data,
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useCreateConditionalRecurringObligationFromImport() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      input,
      idempotencyKey,
    }: {
      input: ConditionalRecurringObligationFromImportInput;
      idempotencyKey: string;
    }) =>
      (
        await api.post<ConditionalRecurringObligation>(
          "/finance/cashflow/conditional-obligations/from-import",
          input,
          { headers: { "Idempotency-Key": idempotencyKey } },
        )
      ).data,
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useUpdateConditionalRecurringObligation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      ...input
    }: Partial<ConditionalRecurringObligationInput> & { id: string }) =>
      (
        await api.patch<ConditionalRecurringObligation>(
          `/finance/cashflow/conditional-obligations/${id}`,
          input,
        )
      ).data,
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useDeleteConditionalRecurringObligation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/finance/cashflow/conditional-obligations/${id}`);
    },
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useCreateScheduledFinanceItem(
  seriesEvidenceId?: string | null,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (item: ScheduledFinanceItemInput) => {
      if (seriesEvidenceId) {
        const { data } = await api.post<{ schedule_id: string }>(
          `/finance/imports/recurring-expense-proposals/${encodeURIComponent(seriesEvidenceId)}/decision`,
          {
            action: "create",
            schedule: normalizeScheduledFinanceItemInput(item),
          },
        );
        return data;
      }
      const { data } = await api.post<ScheduledFinanceItem>(
        "/finance/cashflow/items",
        normalizeScheduledFinanceItemInput(item),
      );
      return data;
    },
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useUpdateScheduledFinanceItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      is_active,
      ...item
    }: ScheduledFinanceItemInput & { id: string; is_active?: boolean }) => {
      const normalizedItem = normalizeScheduledFinanceItemInput(item);
      const update = {
        name: normalizedItem.name,
        account_id: normalizedItem.account_id,
        category_id: normalizedItem.category_id,
        currency: normalizedItem.currency,
        cadence: normalizedItem.cadence,
        due_month:
          normalizedItem.cadence === "annual" ? normalizedItem.due_month : null,
        due_day: normalizedItem.due_day,
        amount_method: normalizedItem.amount_method,
        fixed_amount_pln: normalizedItem.fixed_amount_pln,
        ...(is_active !== undefined ? { is_active } : {}),
      };
      const { data } = await api.patch<ScheduledFinanceItem>(
        `/finance/cashflow/items/${id}`,
        update,
      );
      return data;
    },
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useDeleteScheduledFinanceItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      await api.delete(`/finance/cashflow/items/${id}`);
    },
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}

export function useConfirmScheduledFinanceItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      id,
      due_date,
      expected_amount_pln,
    }: {
      id: string;
      due_date: string;
      expected_amount_pln: number;
    }) => {
      const { data } = await api.post<ScheduledFinanceConfirmation>(
        `/finance/cashflow/items/${id}/confirm`,
        { due_date, expected_amount_pln },
      );
      return data;
    },
    onSuccess: () => invalidateCashflowMutationQueries(queryClient),
  });
}
