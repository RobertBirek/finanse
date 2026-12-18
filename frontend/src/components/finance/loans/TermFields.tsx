import { useEffect, useState } from "react";
import { useDocuments } from "../../../api/documents";
import { useLoanFiles } from "../../../api/loanDocuments";
import { ComparisonFields } from "./ComparisonFields";
import { fileLabel } from "./fileLabel";
import api from "../../../lib/api";
import { formatCalendarDate } from "../../../lib/date";

export type ScheduleSource = { id: string; revision: string };
type Terms = {
  status: "current" | "unavailable" | "stale";
  effective_date: string | null;
  rate_bps: number | null;
  fee: number | null;
  rate_conflict: boolean;
  fee_conflict: boolean;
};

export function TermFields({
  source,
  automatic = false,
  suffix = "",
  loanId = source?.id,
}: {
  source?: ScheduleSource;
  automatic?: boolean;
  suffix?: string;
  loanId?: string;
}) {
  const schedule = useTerms(
    source
      ? `/finance/loans/${source.id}/schedule/${source.revision}/terms`
      : undefined,
  );
  const [open, setOpen] = useState(false);
  const [compare, setCompare] = useState(false);
  const links = useLoanFiles((open || automatic) && !!loanId);
  const related =
    links.data?.filter((file) => file.available && file.loan_id === loanId) ??
    [];
  const [documentId, setDocumentId] = useState("");
  const assigned = links.data?.filter((file) => file.loan_id === loanId) ?? [];
  const hints = schedule.terms;
  // Only fall back when the schedule supplies neither value. Never merge sources.
  const fallback =
    automatic &&
    !open &&
    !links.isError &&
    !schedule.pending &&
    hints?.status !== "stale" &&
    hints?.rate_bps == null &&
    hints?.fee == null &&
    !hints?.fee_conflict &&
    !hints?.rate_conflict &&
    assigned.length === 1 &&
    related.length === 1
      ? related[0]
      : undefined;
  const selectedId = fallback?.document_id ?? documentId;
  return (
    <>
      <div className="col-span-full min-w-0">
        {automatic &&
          !open &&
          (links.isError ? (
            <p role="alert">Nie udało się sprawdzić przypisanych dokumentów.</p>
          ) : fallback ? (
            <p className="break-words">Źródło warunków · {fallback.name}</p>
          ) : assigned.length > 1 ? (
            <p>
              Przypisano kilka dokumentów. Sprawdź aktualność warunków w umowie
              i aneksach.
            </p>
          ) : null)}
        {open && loanId && (
          <label className="mb-3 block">
            <input
              type="checkbox"
              checked={compare}
              onChange={(event) => {
                setCompare(event.target.checked);
                setDocumentId("");
              }}
            />{" "}
            Porównaj przypisane dokumenty
            <span className="block text-xs">
              Zmiana trybu resetuje stopę i prowizję.
            </span>
          </label>
        )}
        {compare ? null : open ? (
          <DocumentPicker
            loanId={loanId}
            value={documentId}
            onSelect={setDocumentId}
          />
        ) : (
          <button
            type="button"
            className="btn-secondary"
            disabled={schedule.pending || schedule.terms?.status === "stale"}
            onClick={() => {
              setDocumentId(selectedId);
              setOpen(true);
            }}
          >
            Odczytaj umowę lub aneks
          </button>
        )}
      </div>
      {automatic && links.isPending ? (
        <p role="status">Sprawdzanie dokumentów…</p>
      ) : compare && loanId ? (
        <ComparisonFields
          key={JSON.stringify([loanId, related.map((file) => file.id)])}
          loanId={loanId}
          files={related}
          loading={links.isPending}
          failed={links.isError}
          suffix={suffix}
        />
      ) : (
        <Fields
          key={selectedId}
          documentId={selectedId}
          schedule={schedule}
          hasSchedule={!!source}
          suffix={suffix}
        />
      )}
    </>
  );
}

function DocumentPicker({
  loanId,
  value,
  onSelect,
}: {
  loanId?: string;
  value: string;
  onSelect: (id: string) => void;
}) {
  const docs = useDocuments({ archived: false, status: "done" });
  const links = useLoanFiles(!!loanId);
  const related = loanId
    ? (links.data?.filter((f) => f.available && f.loan_id === loanId) ?? [])
    : [];
  const files =
    docs.data?.pages
      .flatMap((page) => page.items)
      .filter(
        (file) =>
          file.mime_type === "application/pdf" &&
          !file.archived_at &&
          !(loanId && links.data?.some((f) => f.document_id === file.id)),
      ) ?? [];
  return (
    <>
      <p className="mb-2">
        Wybierz aktualny dokument tego kredytu. Zmiana pliku zastępuje oba pola
        poniżej. Warunki z różnych dokumentów nie są łączone.
      </p>
      <label>
        Umowa lub aneks (tekstowy PDF)
        <select
          className="input mt-1 w-full"
          value={value}
          onChange={(event) => onSelect(event.target.value)}
        >
          <option value="">Bez osobnego dokumentu</option>
          {value &&
            !related.some((f) => f.document_id === value) &&
            !files.some((file) => file.id === value) && (
              <option value={value} disabled>
                Dokument poza listą. Wybierz ponownie.
              </option>
            )}
          {related.length > 0 && (
            <optgroup label="Przypisane do kredytu">
              {related.map((f) => (
                <option key={f.id} value={f.document_id}>
                  {fileLabel(f.ordinal)} · {f.name}
                </option>
              ))}
            </optgroup>
          )}
          {files.map((file) => (
            <option key={file.id} value={file.id}>
              {file.original_name} ·{" "}
              {formatCalendarDate(file.created_at.slice(0, 10))}
            </option>
          ))}
        </select>
      </label>
      {docs.isError ? (
        <p role="alert">Nie udało się pobrać dokumentów.</p>
      ) : docs.isPending ? (
        <p>Pobieranie dokumentów…</p>
      ) : (
        !related.length &&
        !files.length && <p>Brak gotowych plików PDF na pobranych stronach.</p>
      )}
      {docs.hasNextPage && (
        <button
          type="button"
          className="btn-secondary"
          disabled={docs.isFetchingNextPage}
          onClick={() => void docs.fetchNextPage()}
        >
          Pokaż więcej dokumentów
        </button>
      )}
    </>
  );
}

function useTerms(url?: string) {
  const [terms, setTerms] = useState<Terms>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    api
      .get<Terms>(url, {
        signal: controller.signal,
      })
      .then(({ data }) => {
        if (!controller.signal.aborted) setTerms(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [url]);
  return { terms, pending: !!url && !terms && !failed };
}

function Fields({
  documentId,
  schedule,
  suffix,
  hasSchedule,
}: {
  documentId: string;
  schedule: ReturnType<typeof useTerms>;
  suffix: string;
  hasSchedule: boolean;
}) {
  const document = useTerms(
    documentId ? `/finance/loans/documents/${documentId}/terms` : undefined,
  );
  const { terms, pending } = documentId ? document : schedule;
  const current = terms?.status === "current" ? terms : undefined;
  const decimal = (n?: number | null) =>
    n == null ? "" : (n / 100).toFixed(2).replace(".", ",");
  const notice = pending
    ? documentId
      ? "Odczyt warunków z dokumentu…"
      : "Odczyt warunków z harmonogramu…"
    : terms?.status === "stale"
      ? "Źródło jest nieaktualne. Odśwież harmonogram lub wybierz tryb ręczny."
      : !current
        ? "Nie można odczytać dokumentu. Sprawdź warunki w banku i wpisz je ręcznie."
        : [
            !documentId && current.effective_date
              ? "Harmonogram od " +
                formatCalendarDate(current.effective_date) +
                "."
              : "",
            current.rate_conflict
              ? "Stopa niejednoznaczna lub nieobsługiwana."
              : current.rate_bps == null
                ? "Brak stałej stopy rocznej."
                : "Uzupełniono stopę roczną.",
            current.fee_conflict
              ? "Prowizja niejednoznaczna lub nieobsługiwana."
              : current.fee == null
                ? "Brak kwotowej prowizji."
                : "Uzupełniono prowizję.",
            "Sprawdź warunki w banku. Brakujące wartości wpisz ręcznie.",
          ].join(" ");
  return (
    <>
      {(hasSchedule || documentId) && (
        <p role="status" className="col-span-full text-sm">
          {notice}
        </p>
      )}
      {documentId && current && (
        <label className="col-span-full">
          <input type="checkbox" required /> Potwierdzam, że warunki dotyczą
          tego kredytu i uwzględniają aktualne aneksy.
        </label>
      )}
      <label>
        {suffix ? "Stopa roczna (%)" : "Oprocentowanie roczne (%)"}
        <input
          key={pending ? "loading" : "rate"}
          name={"rate" + suffix}
          disabled={pending || terms?.status === "stale"}
          defaultValue={decimal(current?.rate_bps)}
          required
          inputMode="decimal"
          className="input mt-1 w-full"
        />
      </label>
      <label>
        {suffix
          ? "Prowizja od każdej nadpłaty (zł)"
          : "Prowizja (zł, wpisz 0 przy braku)"}
        <input
          key={pending ? "loading" : "fee"}
          name={"fee" + suffix}
          disabled={pending || terms?.status === "stale"}
          defaultValue={decimal(current?.fee)}
          required
          inputMode="decimal"
          placeholder="0 jeśli brak"
          className="input mt-1 w-full"
        />
      </label>
    </>
  );
}
