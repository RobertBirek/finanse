import { useState } from "react";
import { Link } from "react-router-dom";
import { type LoanDetail, useLinkLoanPayment } from "../../../api/loans";
import { formatCalendarDate } from "../../../lib/date";
import { formatPLN } from "../../../lib/format";

export function PaymentReview({ loans }: { loans: LoanDetail[] }) {
  const link = useLinkLoanPayment();
  const [notice, setNotice] = useState("");
  const rows = loans
    .flatMap((loan) =>
      loan.is_active
        ? loan.installments
            .filter(
              (item) =>
                item.remaining_pln > 0 &&
                (item.payment_match || item.payment_ambiguous),
            )
            .map((item) => ({ loan, item }))
        : [],
    )
    .sort((a, b) => a.item.due_date.localeCompare(b.item.due_date));
  if (!rows.length && !notice && !link.isError) return null;
  return (
    <section className="card mb-4 space-y-3" aria-label="Uzgadnianie rat">
      <h2 className="text-lg font-semibold">Uzgadnianie rat</h2>
      {notice && <p role="status">{notice}</p>}
      {link.isError && (
        <p role="alert" className="text-sm text-red-500">
          Nie potwierdzono powiązania. Sprawdź aktualne przelewy i ratę przed
          kolejną próbą.
        </p>
      )}
      {rows.length > 0 && (
        <>
          <p className="text-sm">
            Zgadzają się konta, dzień płatności i kwota pozostała do spłaty.
            Potwierdzenie przypisuje istniejący przelew do raty. Saldo rachunku
            się nie zmieni.
          </p>
          <ul className="divide-y divide-gray-500/30">
            {rows.map(({ loan, item }) => {
              const match = item.payment_match;
              const label =
                loan.name + " · rata " + (item.bank_number ?? item.number);
              return (
                <li
                  key={item.id}
                  className="flex flex-wrap items-center justify-between gap-3 py-3"
                >
                  <div className="min-w-0 flex-1 basis-52 break-words">
                    <h3 className="font-medium">{label}</h3>
                    <p className="text-sm">
                      {formatCalendarDate(item.due_date)} ·{" "}
                      {item.paid_pln > 0 ? "Dopłata" : "Pełna rata"} ·{" "}
                      <strong className="tabular-nums">
                        {formatPLN(item.remaining_pln)} PLN
                      </strong>
                    </p>
                    {match && !item.payment_ambiguous ? (
                      <p className="text-sm">
                        Przelew · {match.description || "Bez opisu"}
                      </p>
                    ) : (
                      <p className="text-sm">
                        Kilka możliwych powiązań. Sprawdź przelewy ręcznie.
                      </p>
                    )}
                  </div>
                  {match && !item.payment_ambiguous ? (
                    <button
                      type="button"
                      className="btn-primary"
                      disabled={link.isPending}
                      aria-label={"Potwierdź spłatę · " + label}
                      onClick={() => {
                        setNotice("");
                        link.mutate(
                          {
                            loanId: loan.id,
                            installmentId: item.id,
                            transactionId: match.transaction_id,
                            matchToken: match.token,
                          },
                          {
                            onSuccess: () =>
                              setNotice(
                                "Powiązano przelew ze spłatą · " +
                                  label +
                                  ". Powiązanie możesz cofnąć w szczegółach raty.",
                              ),
                          },
                        );
                      }}
                    >
                      {link.isPending &&
                      link.variables?.matchToken === match.token
                        ? "Zapisywanie…"
                        : "Potwierdź spłatę"}
                    </button>
                  ) : (
                    <Link
                      className="btn-secondary"
                      to={
                        "/settings/finances/loans?loan=" +
                        encodeURIComponent(loan.id)
                      }
                    >
                      Sprawdź raty
                    </Link>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}
