import { useRef } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useAuthStore } from "../stores/authStore";
import {
  captureProcessingActor,
  isProcessingActorCurrent,
  useDocumentProcessingStore,
  type ProcessingActor,
} from "../stores/documentProcessingStore";
import { invalidateFinanceLedger } from "./finance";
import { type Keyed } from "./bankImportTypes";

export const root = "/finance/imports";
export const path = (id: string) => `${root}/${encodeURIComponent(id)}`;
export const headers = (input: Keyed) => ({
  "Idempotency-Key": input.idempotencyKey,
});
export const importQueryKey = (actor: ProcessingActor, ...parts: unknown[]) =>
  ["finance", "imports", actor.ownerId, actor.generation, ...parts] as const;
export function useImportActor(): ProcessingActor {
  const ownerId = useAuthStore((state) => state.user?.id ?? null);
  const generation = useDocumentProcessingStore((state) => state.generation);
  return { ownerId, generation };
}
export function assertActor(actor: ProcessingActor) {
  if (!isProcessingActorCurrent(actor))
    throw new Error("Sesja importu zmieniła się. Otwórz import ponownie.");
}
export async function guarded<T>(
  actor: ProcessingActor,
  operation: () => Promise<T>,
): Promise<T> {
  assertActor(actor);
  const value = await operation();
  assertActor(actor);
  return value;
}
export function useImportMutation<Input, Output>(
  operation: (input: Input, actor: ProcessingActor) => Promise<Output>,
  ledger = false,
) {
  const client = useQueryClient();
  const actor = useImportActor();
  const lastActor = useRef<ProcessingActor>();
  const mutation = useMutation({
    retry: false,
    onMutate: () => {
      assertActor(actor);
      lastActor.current = captureProcessingActor();
      return actor;
    },
    mutationFn: (input: Input) => guarded(actor, () => operation(input, actor)),
    onSuccess: (_result, _input, context) => {
      if (!isProcessingActorCurrent(context)) return;
      client.invalidateQueries({ queryKey: importQueryKey(context) });
      if (ledger) invalidateFinanceLedger(client);
    },
  });
  return {
    ...mutation,
    data: isProcessingActorCurrent(lastActor.current)
      ? mutation.data
      : undefined,
  };
}
