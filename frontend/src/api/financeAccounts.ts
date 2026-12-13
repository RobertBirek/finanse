import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import api from "../lib/api";
import { useAuthStore } from "../stores/authStore";
import type { CardConfig } from "./creditCards";
import type { OpeningBalanceInput } from "./openingBalances";
import {
  type Account,
  type Category,
  type AccountUpdateInput,
  type CategoryUpdateInput,
} from "./financeTypes";
import { invalidateFinanceLedger } from "./financeInvalidation";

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
