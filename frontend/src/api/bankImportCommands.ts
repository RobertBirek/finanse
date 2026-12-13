import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { AxiosError } from "axios";
import api from "../lib/api";
import {
  type ImportKind,
  type ImportBatch,
  type ImportUploadResult,
  type ImportJob,
  type ImportPreview,
  type CommitRequest,
  type CommitResult,
  type DecisionUpdate,
  type PreviewRequest,
  type Keyed,
} from "./bankImportTypes";
import {
  root,
  path,
  headers,
  importQueryKey,
  useImportActor,
  assertActor,
  guarded,
  useImportMutation,
} from "./bankImportSession";

export function useCreateImport() {
  return useImportMutation(
    async (input: Keyed & { kind: ImportKind }) =>
      (
        await api.post<ImportBatch>(
          root,
          { kind: input.kind },
          { headers: headers(input) },
        )
      ).data,
  );
}
export function useUploadImportSource() {
  return useImportMutation(
    async (input: Keyed & { batchId: string; file: File }) => {
      const form = new FormData();
      form.append("file", input.file);
      return (
        await api.post<ImportUploadResult>(
          `${path(input.batchId)}/sources`,
          form,
          {
            headers: {
              ...headers(input),
              "Content-Type": "multipart/form-data",
            },
          },
        )
      ).data;
    },
  );
}
export function useAttachImportDocument() {
  return useImportMutation(
    async (input: Keyed & { batchId: string; documentId: string }) =>
      (
        await api.post<ImportUploadResult>(
          `${path(input.batchId)}/sources/existing`,
          { document_id: input.documentId },
          { headers: headers(input) },
        )
      ).data,
  );
}
export function usePrepareImportSource() {
  return useImportMutation(
    async (input: Keyed & { batchId: string; sourceId: string }) =>
      (
        await api.post<ImportJob>(
          `${path(input.batchId)}/sources/${encodeURIComponent(input.sourceId)}/prepare`,
          null,
          { headers: headers(input) },
        )
      ).data,
  );
}
export function useSaveImportDecisions() {
  return useImportMutation(
    async (input: Keyed & { batchId: string; data: DecisionUpdate }) =>
      (
        await api.put<ImportBatch>(
          `${path(input.batchId)}/decisions`,
          input.data,
          { headers: headers(input) },
        )
      ).data,
  );
}
export function usePreviewImport() {
  return useImportMutation(
    async (input: Keyed & { batchId: string; data: PreviewRequest }) =>
      (
        await api.post<ImportPreview>(
          `${path(input.batchId)}/preview`,
          input.data,
          { headers: headers(input) },
        )
      ).data,
  );
}
export function useCommitImport() {
  return useImportMutation(
    async (input: Keyed & { batchId: string; data: CommitRequest }, actor) => {
      const verify = (value: CommitResult): CommitResult => {
        if (
          value.batch_id !== input.batchId ||
          value.request_hash !== input.data.request_hash ||
          !value.receipt_id
        )
          throw new Error(
            "Nie można potwierdzić wyniku tej decyzji. Sprawdź zapisane potwierdzenie.",
          );
        return value;
      };
      try {
        return verify(
          (
            await api.post<CommitResult>(
              `${path(input.batchId)}/commit`,
              input.data,
              { headers: headers(input) },
            )
          ).data,
        );
      } catch (error) {
        assertActor(actor);
        const status = (error as AxiosError).response?.status;
        if (status && status < 500 && status !== 408) throw error;
        try {
          return verify(
            (
              await api.get<CommitResult>(
                `${path(input.batchId)}/commands/${encodeURIComponent(input.idempotencyKey)}`,
              )
            ).data,
          );
        } catch {
          throw error;
        }
      }
    },
    true,
  );
}
export function useImportCommandResult(batchId: string, key: string | null) {
  const actor = useImportActor();
  return useQuery({
    queryKey: importQueryKey(actor, batchId, "command", key),
    enabled: !!actor.ownerId && !!key,
    retry: false,
    queryFn: ({ signal }) =>
      guarded(
        actor,
        async () =>
          (
            await api.get<CommitResult>(
              `${path(batchId)}/commands/${encodeURIComponent(key!)}`,
              { signal },
            )
          ).data,
      ),
  });
}
export function useArchiveImport() {
  return useImportMutation(
    async (input: Keyed & { batchId: string }) =>
      (
        await api.post<ImportBatch>(`${path(input.batchId)}/archive`, null, {
          headers: headers(input),
        })
      ).data,
  );
}
export function importError(error: unknown): string {
  const data = (
    error as AxiosError<{ detail?: string; code?: string }> | undefined
  )?.response?.data;
  return (
    data?.detail ??
    data?.code ??
    (error instanceof Error
      ? error.message
      : "Nie udało się wykonać operacji importu.")
  );
}

export function useSeriesDecision() {
  const actor = useImportActor();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      evidenceId,
      ...decision
    }: {
      evidenceId: string;
      action: "manual" | "link" | "create";
      schedule_id?: string;
      schedule?: import("./finance").ScheduledFinanceItemInput;
    }) =>
      guarded(
        actor,
        async () =>
          (
            await api.post(
              `${root}/recurring-expense-proposals/${evidenceId}/decision`,
              decision,
            )
          ).data,
      ),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: ["finance", "cashflow"] }),
  });
}
