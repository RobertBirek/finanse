import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { LoanFile } from "../../../api/loanDocuments";
import api from "../../../lib/api";
import { formatCalendarDate } from "../../../lib/date";
import { fileLabel } from "./fileLabel";

type Evidence = {
  link_id: string;
  status: "current" | "unavailable";
  rate_bps: number | null;
  fee: number | null;
  effective_date: string | null;
  original_amount: number | null;
  remaining_amount: number | null;
  rate_conflict: boolean;
  fee_conflict: boolean;
  original_conflict: boolean;
  remaining_conflict: boolean;
  date_conflict: boolean;
};
type Pair = [LoanFile, LoanFile];
const rows = [
  ["rate_bps", "Stopa roczna", "rate_conflict", "%"],
  ["fee", "Prowizja od nadpłaty", "fee_conflict", "zł"],
  ["original_amount", "Kwota udzielona", "original_conflict", "zł"],
  ["remaining_amount", "Pozostały kapitał w PDF", "remaining_conflict", "zł"],
  ["effective_date", "Wejście w życie", "date_conflict", ""],
] as const;
const decimal = (n: number) => (n / 100).toFixed(2).replace(".", ",");
const title = (file: LoanFile) => fileLabel(file.ordinal) + " · " + file.name;

export function ComparisonFields({
  loanId,
  files,
  suffix,
  loading,
  failed,
}: {
  loanId: string;
  files: LoanFile[];
  suffix: string;
  loading: boolean;
  failed: boolean;
}) {
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const a = files.find((f) => f.id === first);
  const b = files.find((f) => f.id === second);
  return (
    <section
      className="col-span-full min-w-0 space-y-3 rounded-xl border border-gray-500 p-3"
      aria-label="Porównanie dokumentów"
    >
      {loading ? (
        <p role="status">Pobieranie przypisań…</p>
      ) : failed ? (
        <p role="alert">Nie udało się sprawdzić przypisań.</p>
      ) : files.length < 2 ? (
        <p>
          Przypisz do tego kredytu co najmniej dwa dostępne pliki PDF w sekcji
          „Umowy i aneksy”.
        </p>
      ) : (
        <>
          <p>
            Wybierz dwa pliki. Numer aneksu i data nie rozstrzygają, które
            warunki obowiązują.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            {["A", "B"].map((letter, i) => (
              <label key={letter} className="min-w-0">
                Dokument {letter}
                <select
                  className="input mt-1 w-full"
                  required
                  value={i ? second : first}
                  onChange={(event) =>
                    (i ? setSecond : setFirst)(event.target.value)
                  }
                >
                  <option value="">Wybierz PDF</option>
                  {files.map((file) => (
                    <option
                      key={file.id}
                      value={file.id}
                      disabled={file.id === (i ? first : second)}
                    >
                      {title(file)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {a && b && (
            <ReadPair
              key={first + second}
              loanId={loanId}
              pair={[a, b]}
              suffix={suffix}
            />
          )}
        </>
      )}
    </section>
  );
}

function ReadPair({
  loanId,
  pair,
  suffix,
}: {
  loanId: string;
  pair: Pair;
  suffix: string;
}) {
  const [first, second] = pair.map((file) => file.id);
  const result = useQuery({
    queryKey: ["documents", "loan-comparison", loanId, first, second],
    queryFn: async ({ signal }) =>
      (
        await api.get<Evidence[]>(
          "/finance/loans/" + loanId + "/document-comparison",
          { params: { first, second }, signal },
        )
      ).data,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  if (result.isFetching) return <p role="status">Odczyt obu dokumentów…</p>;
  const data = result.data;
  if (
    result.isError ||
    !data ||
    data.length !== 2 ||
    data.some(
      (item, i) => item.link_id !== pair[i].id || item.status !== "current",
    )
  )
    return (
      <p role="alert">
        Nie można porównać tej pary. Sprawdź przypisania i tekst w PDF lub
        wybierz inne dokumenty.
      </p>
    );
  return <Review data={data} pair={pair} suffix={suffix} />;
}

function Review({
  data,
  pair,
  suffix,
}: {
  data: Evidence[];
  pair: Pair;
  suffix: string;
}) {
  const [rate, setRate] = useState("");
  const [fee, setFee] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const items = [
    {
      key: "rate_bps",
      name: "rate",
      label: "Stopa roczna (%)",
      source: rate,
      choose: setRate,
      conflict: "rate_conflict",
    },
    {
      key: "fee",
      name: "fee",
      label: "Prowizja od nadpłaty (zł)",
      source: fee,
      choose: setFee,
      conflict: "fee_conflict",
    },
  ] as const;
  return (
    <>
      <div className="grid grid-cols-2 gap-x-3 gap-y-1">
        {pair.map((file, i) => (
          <strong key={file.id} className="break-words">
            {i ? "B" : "A"} · {title(file)}
          </strong>
        ))}
        {rows.map(([key, label, conflict, unit]) => {
          const values = data.map((item) =>
            item[conflict] ? null : item[key],
          );
          const differs =
            values.every((v) => v != null) && values[0] !== values[1];
          return (
            <div
              key={key}
              className="col-span-full grid grid-cols-2 gap-x-3 border-t border-gray-500/40 py-2"
            >
              <p className="col-span-full font-medium">
                {label}
                {differs && (
                  <span className="ml-2 text-xs font-semibold text-amber-700 dark:text-amber-300">
                    Różne wartości
                  </span>
                )}
              </p>
              {values.map((v, i) => (
                <span key={i} className="break-words tabular-nums">
                  <span className="sr-only">{i ? "B" : "A"} </span>
                  {data[i][conflict]
                    ? "Niejednoznaczne"
                    : v == null
                      ? "Brak danych"
                      : typeof v === "string"
                        ? formatCalendarDate(v)
                        : decimal(v) + " " + unit}
                </span>
              ))}
            </div>
          );
        })}
      </div>
      <p>
        Kapitał po racie sprawdź w harmonogramie. Kwoty i daty z PDF służą tylko
        do porównania.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        {items.map((item) => (
          <label key={item.name} className="min-w-0">
            Źródło · {item.label}
            <select
              className="input mt-1 w-full"
              required
              value={item.source}
              onChange={(event) => {
                item.choose(event.target.value);
                setConfirmed(false);
              }}
            >
              <option value="">Wybierz źródło</option>
              {data.map((doc, i) => {
                const v = doc[item.key];
                return v != null && !doc[item.conflict] ? (
                  <option key={doc.link_id} value={doc.link_id}>
                    {i ? "B" : "A"} · {decimal(v)} · {title(pair[i])}
                  </option>
                ) : null;
              })}
              <option value="manual">Wpiszę ręcznie</option>
            </select>
          </label>
        ))}
      </div>
      <label className="block">
        <input
          type="checkbox"
          required
          disabled={!rate || !fee}
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
        />{" "}
        Potwierdzam aktualność wybranych warunków i używam ich tylko w tej
        symulacji.
      </label>
      {confirmed && (
        <div className="grid gap-3 sm:grid-cols-2">
          {items.map((item) => {
            const v = data.find((doc) => doc.link_id === item.source)?.[
              item.key
            ];
            return (
              <label key={item.name}>
                {item.label}
                <input
                  name={item.name + suffix}
                  required
                  readOnly={v != null}
                  inputMode="decimal"
                  defaultValue={v == null ? "" : decimal(v)}
                  className="input mt-1 w-full"
                />
              </label>
            );
          })}
        </div>
      )}
    </>
  );
}
