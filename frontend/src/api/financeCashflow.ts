import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "../lib/api";
import {
  type ScheduledFinanceItem,
  type FinanceSettings,
  type FinanceSettingsUpdate,
  type ScheduledFinanceItemInput,
  type ConditionalRecurringObligation,
  type ConditionalRecurringObligationInput,
  type ConditionalRecurringObligationFromImportInput,
  type ScheduledFinanceConfirmation,
  type CashflowForecast,
  type CashflowWindow,
} from "./financeTypes";
import { invalidateCashflowMutationQueries } from "./financeInvalidation";

function normalizeScheduledFinanceItemInput(
  item: ScheduledFinanceItemInput,
): ScheduledFinanceItemInput {
  return item.amount_method === "last_actual"
    ? { ...item, fixed_amount_pln: null }
    : item;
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

export function useCashflowComparison() {
  return useQuery({
    queryKey: ["finance", "cashflow", "forecast", "comparison"],
    queryFn: async ({ signal }) =>
      (
        await api.get<CashflowWindow[]>("/finance/cashflow/comparison", {
          signal,
        })
      ).data,
    staleTime: 0,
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
