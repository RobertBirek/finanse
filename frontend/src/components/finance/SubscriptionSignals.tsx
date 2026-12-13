import type { SubscriptionReview } from "../../api/bankImports";
import type { Account } from "../../api/finance";
import { sourceMoney } from "./imports/importPresentation";

const labels = {
  expected: "Kolejny przewidywany termin",
  not_seen: "Brak w historii po przewidywanym terminie",
  ambiguous: "Kolejne obciążenia wymagają sprawdzenia",
};

export function SubscriptionSignals({
  items,
  accounts,
}: {
  items: SubscriptionReview[];
  accounts: Pick<Account, "id" | "name">[];
}) {
  if (!items.length) return null;
  return (
    <section className="space-y-3">
      <h3 className="font-semibold">Możliwe subskrypcje miesięczne</h3>
      <p className="text-sm text-gray-400">
        Trzy miesiące historii konta, w tym przynajmniej jedna płatność z
        wyciągu. Dopasowanie nie zmienia salda ani prognozy.
      </p>
      {items.map((item) => {
        const [first, previous, latest] = item.charges;
        const delta = latest.amount - previous.amount;
        const fx =
          item.possible_billing_currency &&
          item.currency !== item.possible_billing_currency;
        return (
          <article
            key={JSON.stringify([
              item.account_id,
              item.merchant,
              item.expected,
            ])}
            className="space-y-2 rounded-lg border border-gray-700 p-3 text-sm"
          >
            <h4 className="break-words font-semibold">
              {item.merchant} ·{" "}
              {accounts.find((a) => a.id === item.account_id)?.name ??
                item.currency}
            </h4>
            <p
              className={
                item.status === "expected" ? "text-gray-300" : "text-amber-300"
              }
            >
              {labels[item.status]} · {item.expected}
            </p>
            {item.status === "not_seen" && (
              <p>Sprawdź, czy wczytano aktualny wyciąg.</p>
            )}
            {delta !== 0 && (
              <p>
                {fx
                  ? "Zmiana obciążenia"
                  : first.amount === previous.amount
                    ? "Możliwa zmiana ceny"
                    : "Zmiana kwoty"}
                : {delta > 0 ? "+" : ""}
                {sourceMoney(delta, item.currency)}
              </p>
            )}
            {fx && (
              <p>
                Możliwa waluta usługi: {item.possible_billing_currency}. Samo
                obciążenie w {item.currency} nie potwierdza zmiany ceny.
              </p>
            )}
            {item.multiple_schedules ? (
              <p>Pasuje kilka harmonogramów. Sprawdź ręcznie.</p>
            ) : (
              item.schedule && <p>Pasujący harmonogram: {item.schedule}</p>
            )}
            <details>
              <summary className="cursor-pointer">Porównaj płatności</summary>
              <ul>
                {item.charges.map((c) => (
                  <li
                    className="flex flex-wrap justify-between gap-2"
                    key={c.day}
                  >
                    <span>
                      {c.day} · {c.statement ? "wyciąg" : "księga"}
                    </span>
                    <span>{sourceMoney(c.amount, item.currency)}</span>
                  </li>
                ))}
              </ul>
            </details>
          </article>
        );
      })}
    </section>
  );
}
