import { useQuery } from "@tanstack/react-query";
import api from "../lib/api";
import {
  root,
  importQueryKey,
  useImportActor,
  guarded,
  useImportMutation,
} from "./bankImportSession";

export interface SavedRecipientHint {
  id: string;
  category_id: string;
  account_suffix: string | null;
  updated_at: string;
}

export function useRecipientHints() {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, "recipient-hints"),
    enabled: !!actor.ownerId,
    retry: false,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<SavedRecipientHint[]>(`${root}/recipient-hints`, {
              signal,
            })
          ).data,
      ),
  });
}

export function useDeleteRecipientHint() {
  return useImportMutation(async (id: string) => {
    await api.delete(`${root}/recipient-hints/${encodeURIComponent(id)}`);
  });
}
