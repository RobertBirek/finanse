import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import api from "../lib/api";
import { useAuthStore } from "../stores/authStore";
import type { previewMonthly } from "./repaymentStrategy";

export type PlanSave = {
  request_id: string;
  preview_key: string;
  scenario: Parameters<typeof previewMonthly>[0];
};
export type Goal = {
  id: string;
  loan_id: string;
  name: string;
  month: string;
  principal: number;
  fee: number;
  confirmed: number;
  changed: boolean;
  status: "done" | "partial" | "future" | "open" | "missed";
};
export type Progress = {
  id: string;
  start_month: string;
  version: number;
  archived: boolean;
  strategy: "avalanche" | "snowball";
  planned: number;
  credited: number;
  goals: Goal[];
};
const base = "/finance/loans/strategies/tracking";
function useKey() {
  const owner = useAuthStore((s) => s.user?.id);
  return ["finance", "payoff-progress", owner] as const;
}
export function useProgress(enabled: boolean) {
  return useQuery({
    queryKey: useKey(),
    enabled,
    queryFn: async ({ signal }) =>
      (await api.get<Progress[]>(base, { signal })).data,
    retry: false,
    gcTime: 0,
  });
}
type Edit = { plan: string; version: number } & (
  { target: string; confirmed: number } | { archive: true }
);
export function usePlanUpdate() {
  const client = useQueryClient();
  const queryKey = useKey();
  return useMutation({
    mutationFn: async (input: PlanSave | Edit) => {
      if ("scenario" in input) await api.post(base, input);
      else if ("archive" in input)
        await api.post(base + "/" + input.plan + "/archive", {
          version: input.version,
        });
      else
        await api.put(base + "/" + input.plan + "/targets/" + input.target, {
          version: input.version,
          confirmed: input.confirmed,
        });
    },
    retry: false,
    onSettled: () => client.invalidateQueries({ queryKey }),
  });
}
