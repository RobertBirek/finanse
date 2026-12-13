import {
  keepPreviousData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import api from "../lib/api";
import {
  type FinancialSummary,
  type FinancialPeriod,
  type CategorySummary,
  type CategoryBudget,
  type BudgetStatusResponse,
} from "./financeTypes";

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
