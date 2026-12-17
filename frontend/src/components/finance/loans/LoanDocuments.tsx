import { fileLabel } from "./fileLabel";
import { useState } from "react";
import { useDocuments } from "../../../api/documents";
import {
  type LoanFile,
  useLoanFiles,
  useMatchFile,
  useChangeLink,
} from "../../../api/loanDocuments";
import type { Loan } from "../../../api/loans";
import { formatCalendarDate } from "../../../lib/date";

function gaps(files: LoanFile[]) {
  const numbers = files.flatMap((f) => (f.ordinal === null ? [] : [f.ordinal]));
  const unique = new Set(numbers);
  return [
    !unique.has(0) && "Brak umowy podstawowej.",
    unique.size !== numbers.length && "Powtórzony numer lub kilka umów.",
    [...unique].some((n) => n > 1 && !unique.has(n - 1)) &&
      "Luka w numeracji aneksów.",
    files.some((f) => f.ordinal === null) &&
      "Nie ustalono kolejności wszystkich aneksów.",
  ]
    .filter(Boolean)
    .join(" ");
}

export function LoanDocuments({ loans }: { loans: Loan[] }) {
  const [open, setOpen] = useState(false);
  return (
    <details
      className="card mt-4"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="cursor-pointer font-semibold">Umowy i aneksy</summary>
      {open && <Links loans={loans} />}
    </details>
  );
}
function Links({ loans }: { loans: Loan[] }) {
  const files = useLoanFiles();
  const docs = useDocuments({ archived: false, status: "done" });
  const [id, choose] = useState("");
  const [manual, setManual] = useState("");
  const [removing, setRemoving] = useState("");
  const match = useMatchFile(id);
  const change = useChangeLink();
  const selected = match.data?.suggested_id ?? manual;
  const linked = files.data ?? [];
  const available =
    docs.data?.pages
      .flatMap((p) => p.items)
      .filter(
        (f) =>
          f.mime_type === "application/pdf" &&
          !f.archived_at &&
          !linked.some((l) => l.document_id === f.id),
      ) ?? [];
  function reset(value = "") {
    choose(value);
    setManual("");
    setRemoving("");
    change.reset();
  }
  if (files.isPending) return <p>Wczytywanie powiązań…</p>;
  if (files.isError) return <p role="alert">Nie udało się pobrać powiązań.</p>;
  return (
    <div className="mt-3 space-y-3 text-sm">
      <p>
        Wybierz tekstowy PDF z Dokumentów. Sprawdzimy numer umowy i
        zaproponujemy kredyt. Dopiero zatwierdzenie zapisze powiązanie.
      </p>
      <label className="block">
        Dokument do przypisania
        <select
          className="input mt-1 w-full"
          value={id}
          disabled={change.isPending}
          onChange={(e) => reset(e.target.value)}
        >
          <option value="">Wybierz PDF</option>
          {available.map((f) => (
            <option key={f.id} value={f.id}>
              {f.original_name} ·{" "}
              {formatCalendarDate(f.created_at.slice(0, 10))}
            </option>
          ))}
        </select>
      </label>
      {docs.isError ? (
        <p role="alert">Nie udało się pobrać dokumentów.</p>
      ) : (
        !docs.isPending &&
        !available.length && <p>Brak wolnych PDF na pobranych stronach.</p>
      )}
      {docs.hasNextPage && (
        <button
          className="btn-secondary"
          disabled={docs.isFetchingNextPage}
          onClick={() => void docs.fetchNextPage()}
        >
          Pokaż więcej dokumentów
        </button>
      )}
      {id &&
        (match.isError ? (
          <p role="alert">
            Sprawdź, czy plik jest dostępną umową lub aneksem z jednoznacznym
            nagłówkiem.
          </p>
        ) : match.isFetching ? (
          <p>Sprawdzanie numeru umowy…</p>
        ) : (
          match.data &&
          available.some((f) => f.id === id) && (
            <>
              <p role="status">
                {fileLabel(match.data.ordinal)} ·{" "}
                {
                  {
                    schedule: "Numer umowy zgodny z aktywnym harmonogramem.",
                    confirmed: "Numer umowy zgodny z przypisanym dokumentem.",
                    ambiguous:
                      "Numer pasuje do kilku kredytów. Sprawdź dokument i wybierz kredyt.",
                    manual:
                      "Brak jednoznacznego dopasowania. Sprawdź dokument i wybierz kredyt.",
                  }[match.data.reason]
                }
              </p>
              <label className="block">
                Kredyt do powiązania
                <select
                  className="input mt-1 w-full"
                  value={selected}
                  disabled={!!match.data.suggested_id || change.isPending}
                  onChange={(e) => setManual(e.target.value)}
                >
                  <option value="">Wybierz kredyt</option>
                  {loans
                    .filter((l) => l.is_active)
                    .map((l) => (
                      <option value={l.id} key={l.id}>
                        {l.name}
                      </option>
                    ))}
                </select>
              </label>
              <button
                className="btn-primary"
                disabled={
                  change.isPending ||
                  !loans.some((l) => l.is_active && l.id === selected)
                }
                onClick={() => {
                  if (match.data)
                    change.mutate(
                      {
                        document: id,
                        loan_id: selected,
                        fingerprint: match.data.fingerprint,
                      },
                      { onSuccess: () => reset() },
                    );
                }}
              >
                Zatwierdź przypisanie
              </button>
            </>
          )
        ))}
      {change.isError && (
        <p role="alert">
          Nie udało się zmienić powiązania. Sprawdź zgodność numerów i odśwież
          listę.
        </p>
      )}
      {linked.length > 0 && (
        <p>
          Kolejność według numerów. Sprawdź daty obowiązywania i zakres zmian
          przed użyciem w symulatorze.
        </p>
      )}
      {loans.map((loan) => {
        const items = linked.filter((f) => f.loan_id === loan.id);
        if (!items.length) return null;
        return (
          <section
            key={loan.id}
            className="rounded-xl border border-gray-600 p-3"
          >
            <h3 className="font-semibold">{loan.name}</h3>
            {gaps(items) && <p className="my-2">{gaps(items)}</p>}
            <ol>
              {items.map((f) => (
                <li
                  className="flex flex-wrap items-center justify-between gap-2 py-2"
                  key={f.id}
                >
                  <span className="break-all">
                    {fileLabel(f.ordinal)} · {f.name}
                    {!f.available && " (niedostępny)"}
                  </span>
                  {removing === f.id ? (
                    <div>
                      <button
                        className="btn-secondary"
                        disabled={change.isPending}
                        onClick={() =>
                          change.mutate(
                            { remove: f.id },
                            { onSuccess: () => reset() },
                          )
                        }
                      >
                        Potwierdź odłączenie
                      </button>
                      <button
                        className="btn-secondary"
                        onClick={() => setRemoving("")}
                        disabled={change.isPending}
                      >
                        Anuluj
                      </button>
                    </div>
                  ) : (
                    <button
                      className="btn-secondary"
                      disabled={change.isPending}
                      onClick={() => setRemoving(f.id)}
                    >
                      Odłącz
                    </button>
                  )}
                </li>
              ))}
            </ol>
          </section>
        );
      })}
    </div>
  );
}
