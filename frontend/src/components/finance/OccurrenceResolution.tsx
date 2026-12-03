import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import api from "../../lib/api";
import { formatPLN } from "../../lib/format";
import type { CashflowSuggestion } from "../../api/finance";

type Candidate = {
  transaction_id: string;
  date: string;
  description: string;
  amount_pln: number;
};

export function OccurrenceResolution({
  suggestion,
}: {
  suggestion: CashflowSuggestion;
}) {
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const path = `/finance/scheduled-items/${suggestion.scheduled_item_id}/occurrences/${suggestion.due_date}`;
  const candidates = useQuery({
    queryKey: [
      "finance",
      "occurrence-candidates",
      suggestion.scheduled_item_id,
      suggestion.due_date,
    ],
    queryFn: async () =>
      (await api.get<Candidate[]>(`${path}/candidates`)).data,
    enabled: open && !suggestion.resolution,
    retry: false,
  });
  const mutation = useMutation({
    mutationFn: async (choice: string) => {
      if (choice === "clear") await api.delete(`${path}/resolution`);
      else
        await api.put(
          `${path}/resolution`,
          choice === "unpaid"
            ? { decision: "not_performed" }
            : { decision: "linked", transaction_id: choice },
        );
    },
    onSuccess: async () => {
      setOpen(false);
      await client.invalidateQueries({ queryKey: ["finance", "cashflow"] });
      await client.invalidateQueries({ queryKey: ["finance", "review-queue"] });
      await client.invalidateQueries({
        queryKey: ["finance", "occurrence-candidates"],
      });
    },
  });
  if (suggestion.source !== "recurring" || !suggestion.due_date) return null;
  if (suggestion.resolution)
    return (
      <div className="text-sm">
        <span className="mr-2 text-gray-400">
          {suggestion.resolution === "linked"
            ? "Powiązano z transakcją"
            : "Jeszcze niewykonana"}
        </span>
        <button
          className="btn-secondary"
          disabled={mutation.isPending}
          onClick={() => mutation.mutate("clear")}
        >
          Cofnij decyzję
        </button>
        {mutation.isError && (
          <p role="alert" className="text-red-400">
            Nie udało się cofnąć decyzji.
          </p>
        )}
      </div>
    );
  if (!["match_uncertain", "overdue_uncertain"].includes(suggestion.status))
    return null;
  return (
    <div className="text-sm">
      {!open ? (
        <button className="btn-secondary" onClick={() => setOpen(true)}>
          Rozstrzygnij
        </button>
      ) : (
        <div className="space-y-2">
          <p>
            Wybierz istniejącą transakcję lub oznacz płatność jako niewykonaną.
          </p>
          {candidates.isLoading && <p role="status">Szukam transakcji…</p>}
          {candidates.isError && (
            <p role="alert" className="text-red-400">
              Nie udało się pobrać transakcji. Odśwież prognozę.
            </p>
          )}
          {candidates.data?.map((candidate) => (
            <button
              key={candidate.transaction_id}
              className="btn-secondary block"
              disabled={mutation.isPending}
              onClick={() => mutation.mutate(candidate.transaction_id)}
            >
              {candidate.date} · {candidate.description} ·{" "}
              {formatPLN(candidate.amount_pln)} PLN
            </button>
          ))}
          {candidates.data?.length === 0 && (
            <p>Brak dostępnych pasujących transakcji.</p>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              className="btn-secondary"
              disabled={mutation.isPending}
              onClick={() => mutation.mutate("unpaid")}
            >
              Jeszcze niewykonana
            </button>
            <button
              className="btn-secondary"
              disabled={mutation.isPending}
              onClick={() => setOpen(false)}
            >
              Anuluj
            </button>
          </div>
          {mutation.isError && (
            <p role="alert" className="text-red-400">
              {isAxiosError(mutation.error) &&
              typeof mutation.error.response?.data?.detail === "string"
                ? mutation.error.response.data.detail
                : "Nie udało się zapisać decyzji."}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
