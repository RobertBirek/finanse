import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import api from "../../lib/api";

type Entry = {
  occurrence_date: string;
  decision: "linked" | "not_performed";
  transaction_id: string | null;
};

export function OccurrenceResolutionHistory({ itemId }: { itemId: string }) {
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const key = ["finance", "occurrence-history", itemId];
  const history = useQuery({
    queryKey: key,
    queryFn: async () =>
      (await api.get<Entry[]>(`/finance/scheduled-items/${itemId}/resolutions`))
        .data,
    enabled: open,
  });
  const clear = useMutation({
    mutationFn: async (due: string) =>
      api.delete(
        `/finance/scheduled-items/${itemId}/occurrences/${due}/resolution`,
      ),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: key });
      await client.invalidateQueries({ queryKey: ["finance", "cashflow"] });
      await client.invalidateQueries({ queryKey: ["finance", "review-queue"] });
    },
  });
  return (
    <div className="w-full text-sm">
      <button
        className="underline text-gray-400"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
      >
        Decyzje o płatnościach
      </button>
      {open && (
        <div className="mt-2 space-y-2">
          {history.isLoading && <p role="status">Pobieranie decyzji…</p>}
          {history.isError && (
            <p role="alert" className="text-red-400">
              Nie udało się pobrać decyzji.
            </p>
          )}
          {history.data?.length === 0 && <p>Brak zapisanych decyzji.</p>}
          {history.data?.map((row) => (
            <div
              key={row.occurrence_date}
              className="flex flex-wrap items-center gap-2"
            >
              <span>
                {row.occurrence_date} ·{" "}
                {row.decision === "linked"
                  ? "Powiązano z transakcją"
                  : "Jeszcze niewykonana"}
              </span>
              <button
                className="btn-secondary"
                disabled={clear.isPending}
                onClick={() => clear.mutate(row.occurrence_date)}
              >
                Cofnij decyzję
              </button>
            </div>
          ))}
          {clear.isError && (
            <p role="alert" className="text-red-400">
              Nie udało się cofnąć decyzji.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
