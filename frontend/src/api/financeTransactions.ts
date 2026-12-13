import { isAxiosError } from "axios";
import { useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "../lib/api";
import { useAuthStore } from "../stores/authStore";
import {
  type ExchangeInput,
  type PostingInput,
  type Transaction,
  type TransactionEditorResponse,
  type TransactionEditorUpdate,
  type TransactionDatesInput,
} from "./financeTypes";
import { invalidateFinanceLedger } from "./financeInvalidation";

export function useTransactions(params?: {
  project_id?: string;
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
