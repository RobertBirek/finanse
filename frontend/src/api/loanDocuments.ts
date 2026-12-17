import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "../lib/api";
import { useAuthStore } from "../stores/authStore";
import { useDocumentProcessingStore } from "../stores/documentProcessingStore";

export type LoanFile = {
  id: string;
  document_id: string;
  loan_id: string;
  ordinal: number | null;
  name: string;
  available: boolean;
};
type Match = {
  suggested_id: string | null;
  fingerprint: string;
  ordinal: number | null;
  reason: "confirmed" | "schedule" | "manual" | "ambiguous";
};
const base = "/finance/loans/documents";
function useKey() {
  const owner = useAuthStore((s) => s.user?.id);
  const generation = useDocumentProcessingStore((s) => s.generation);
  return ["documents", "loan-links", owner, generation] as const;
}
export function useLoanFiles(enabled = true) {
  const key = useKey();
  return useQuery({
    queryKey: key,
    enabled,
    queryFn: async ({ signal }) =>
      (await api.get<LoanFile[]>(base + "/links", { signal })).data,
  });
}
export function useMatchFile(id: string) {
  const key = useKey();
  return useQuery({
    queryKey: [...key, id],
    enabled: !!id,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) =>
      (await api.get<Match>(base + "/" + id + "/match", { signal })).data,
  });
}
type Change =
  | { remove: string }
  | { document: string; loan_id: string; fingerprint: string };
export function useChangeLink() {
  const client = useQueryClient();
  const key = useKey();
  return useMutation({
    mutationFn: async (change: Change) => {
      if ("remove" in change)
        await api.delete(base + "/links/" + change.remove);
      else
        await api.put(base + "/" + change.document + "/link", {
          loan_id: change.loan_id,
          fingerprint: change.fingerprint,
          confirmed: true,
        });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: key, exact: true }),
  });
}
