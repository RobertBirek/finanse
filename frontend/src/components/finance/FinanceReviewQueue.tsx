import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import api from "../../lib/api";

type ReviewItem = {
  kind: "payment" | "document" | "import";
  source_id: string;
  title: string;
  reason: string;
  due_date: string | null;
  href: string;
};
type ReviewQueue = { items: ReviewItem[]; truncated: boolean };

export function FinanceReviewQueue() {
  const query = useQuery({
    queryKey: ["finance", "review-queue"],
    queryFn: async () =>
      (await api.get<ReviewQueue>("/finance/review-queue")).data,
  });
  return (
    <section
      className="card my-6"
      aria-labelledby="finance-review-queue-heading"
    >
      <h2 id="finance-review-queue-heading" className="text-lg font-semibold">
        Do sprawdzenia
      </h2>
      {query.isLoading && (
        <p role="status" className="mt-3 text-sm text-gray-400">
          Pobieranie spraw…
        </p>
      )}
      {query.isError && (
        <p role="alert" className="mt-3 text-sm text-red-400">
          Nie udało się pobrać spraw.{" "}
          <button className="underline" onClick={() => void query.refetch()}>
            Spróbuj ponownie
          </button>
        </p>
      )}
      {query.data?.items.length === 0 && (
        <p className="mt-3 text-sm text-gray-400">Brak spraw do sprawdzenia.</p>
      )}
      {query.data && query.data.items.length > 0 && (
        <ul className="mt-3 divide-y divide-gray-800">
          {query.data.items.map((item) => (
            <li
              key={`${item.kind}:${item.source_id}`}
              className="flex flex-wrap items-center justify-between gap-3 py-3"
            >
              <div>
                <p className="font-medium">{item.title}</p>
                <p className="text-sm text-gray-400">
                  {item.reason}
                  {item.due_date ? ` Termin: ${item.due_date}.` : ""}
                </p>
              </div>
              <Link className="btn-secondary" to={item.href}>
                Otwórz
              </Link>
            </li>
          ))}
        </ul>
      )}
      {query.data?.truncated && (
        <p className="mt-2 text-sm text-gray-400">
          Pokazano pierwsze 12 spraw.
        </p>
      )}
    </section>
  );
}
