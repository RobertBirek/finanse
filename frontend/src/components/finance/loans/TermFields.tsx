import { useEffect, useState } from "react";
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
  suffix = "",
}: {
  source?: ScheduleSource;
  suffix?: string;
}) {
  const [terms, setTerms] = useState<Terms>();
  const [failed, setFailed] = useState(false);
  const id = source?.id,
    revision = source?.revision;
  useEffect(() => {
    if (!id || !revision) return;
    const controller = new AbortController();
    api
      .get<Terms>(`/finance/loans/${id}/schedule/${revision}/terms`, {
        signal: controller.signal,
      })
      .then(({ data }) => {
        if (!controller.signal.aborted) setTerms(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [id, revision]);
  const current = terms?.status === "current" ? terms : undefined;
  const pending = !!source && !terms && !failed;
  const decimal = (n?: number | null) =>
    n == null ? "" : (n / 100).toFixed(2).replace(".", ",");
  const notice = pending
    ? "Odczyt warunków z harmonogramu…"
    : terms?.status === "stale"
      ? "Źródło jest nieaktualne. Odśwież harmonogram lub wybierz tryb ręczny."
      : !current
        ? "Nie można odczytać dokumentu. Sprawdź warunki w banku i wpisz je ręcznie."
        : [
            current.effective_date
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
      {source && (
        <p role="status" className="col-span-full text-sm">
          {notice}
        </p>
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
