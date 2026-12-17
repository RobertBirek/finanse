import { useState } from "react";
import { Link } from "react-router-dom";
import {
  type LoanDetail,
  type LoanInstallment,
  useLinkLoanPayment,
} from "../../../api/loans";
import { formatCalendarDate } from "../../../lib/date";
import { formatPLN } from "../../../lib/format";

function TransferBreakdown({ item }: { item: LoanInstallment }) {
  const proposal = item.payment_proposal;
  if (!proposal) return null;
  const difference = item.remaining_pln - proposal.total_pln;
  return (
    <div className="space-y-1 text-sm">
      {proposal.transfers.some((t) => t.transaction_date !== item.due_date) && (
        <p>Termin przypada w dzień wolny. Sprawdź daty księgowania.</p>
      )}
      <ul className="space-y-1 border-l-2 border-gray-400 pl-3">
        {proposal.transfers.map((t) => (
          <li key={t.transaction_id}>
            {formatCalendarDate(t.transaction_date)} ·{" "}
            {t.description || "Bez opisu"} ·{" "}
            <strong>{formatPLN(t.amount_pln)} PLN</strong>
          </li>
        ))}
      </ul>
      <p>Łącznie {formatPLN(proposal.total_pln)} PLN</p>
      {difference < 0 ? (
        <p>
          Przelew przekracza należność o {formatPLN(-difference)} PLN. Sprawdź
          rozliczenie ręcznie.
        </p>
      ) : difference > 0 ? (
        <p>
          Po potwierdzeniu pozostanie {formatPLN(difference)} PLN do spłaty.
        </p>
      ) : (
        <p>Wpłaty pokrywają całą pozostałą kwotę.</p>
      )}
    </div>
  );
}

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
                (item.payment_match ||
                  item.payment_proposal ||
                  item.payment_ambiguous),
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
            Sprawdź daty i kwoty przelewów między rachunkami kredytu.
            Potwierdzenie przypisuje wskazane przelewy do raty. Saldo rachunku
            się nie zmieni.
          </p>
          <ul className="divide-y divide-gray-500/30">
            {rows.map(({ loan, item }) => {
              const match = item.payment_match;
              const proposal = item.payment_proposal;
              const token = match?.token ?? proposal?.token;
              const ids = match
                ? [match.transaction_id]
                : (proposal?.transfers.map((t) => t.transaction_id) ?? []);
              const action =
                ids.length > 1
                  ? "Potwierdź przelewy (" + ids.length + ")"
                  : proposal && proposal.total_pln < item.remaining_pln
                    ? "Potwierdź część raty"
                    : "Potwierdź spłatę";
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
                      {formatCalendarDate(item.due_date)} · Do spłaty ·{" "}
                      <strong className="tabular-nums">
                        {formatPLN(item.remaining_pln)} PLN
                      </strong>
                    </p>
                    {match && !item.payment_ambiguous ? (
                      <p className="text-sm">
                        Przelew · {match.description || "Bez opisu"}
                      </p>
                    ) : proposal && !item.payment_ambiguous ? (
                      <TransferBreakdown item={item} />
                    ) : (
                      <p className="text-sm">
                        Kilka możliwych powiązań. Sprawdź przelewy ręcznie.
                      </p>
                    )}
                  </div>
                  {token && ids.length > 0 && !item.payment_ambiguous ? (
                    <button
                      type="button"
                      className="btn-primary"
                      disabled={link.isPending}
                      aria-label={action + " · " + label}
                      onClick={() => {
                        setNotice("");
                        link.mutate(
                          {
                            loanId: loan.id,
                            installmentId: item.id,
                            transactionId: ids[0],
                            additionalTransactionIds: ids.slice(1),
                            matchToken: token,
                          },
                          {
                            onSuccess: () =>
                              setNotice(
                                (ids.length > 1
                                  ? "Powiązano przelewy z ratą · "
                                  : "Powiązano przelew ze spłatą · ") +
                                  label +
                                  ". Powiązanie możesz cofnąć w szczegółach raty.",
                              ),
                          },
                        );
                      }}
                    >
                      {link.isPending && link.variables?.matchToken === token
                        ? "Zapisywanie…"
                        : action}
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
