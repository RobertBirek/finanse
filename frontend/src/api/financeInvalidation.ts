import { type QueryClient } from "@tanstack/react-query";

export function invalidateCashflowMutationQueries(queryClient: QueryClient) {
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

export function invalidateFinanceLedger(queryClient: QueryClient) {
  queryClient.invalidateQueries({
    queryKey: ["finance", "reconciliation-history"],
  });
  invalidateCashflowMutationQueries(queryClient);
}
