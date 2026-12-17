import type { AllegroProfile } from "../../../api/allegroPay";
import type { CardSummary, CreditCard } from "../../../api/creditCards";
import type { Account } from "../../../api/finance";
import type { Loan, LoanDetail } from "../../../api/loans";

export const statementMismatch = "Różnica między wyciągiem a księgą";

type Due = { due_date: string; remaining_pln: number };
export type DebtRow = {
  key: string;
  title: string;
  category: string;
  amount: number | null;
  dates: Due[];
  notes: string[];
  href: string;
  minimum?: boolean;
  ledgerDebt?: number;
  statementDifference?: number;
  plans?: { name: string; remaining_principal_pln: number }[];
};

type Sources = {
  loans: Loan[];
  details: LoanDetail[];
  profiles: AllegroProfile[];
  cards: CardSummary[];
  cardDetails: CreditCard[];
  accounts: Account[];
  incomplete: boolean;
  observations: number;
  today: string;
};

function sum(values: number[]) {
  const total = values.reduce((n, value) => n + value, 0);
  return values.every((n) => Number.isSafeInteger(n) && n >= 0) &&
    Number.isSafeInteger(total)
    ? total
    : null;
}

function byDate(a: Due, b: Due) {
  return a.due_date.localeCompare(b.due_date);
}

export function debtOverview(input: Sources) {
  const { loans, details, profiles, cards, cardDetails, accounts, today } =
    input;
  const rows: DebtRow[] = [];
  const tracked = new Set<string>();
  const scheduleAmounts: number[] = [];
  const balances: number[] = [];
  let overlap = false;
  let incomplete = input.incomplete;
  const known = (accountId: string) => {
    if (tracked.has(accountId)) overlap = true;
    tracked.add(accountId);
  };

  function schedule(row: DebtRow, balance: number) {
    if (!row.dates.length && (row.amount === null || row.amount === 0)) {
      row.notes.push(
        row.amount === null ? "Harmonogram niedostępny" : "Brak harmonogramu",
      );
      row.amount = null;
      incomplete = true;
      if (balance < 0) row.ledgerDebt = -balance;
      rows.push(row);
      return;
    }
    if (
      row.amount === null ||
      sum(row.dates.map((i) => i.remaining_pln)) !== row.amount
    ) {
      incomplete = true;
      row.notes.push("Sprawdź kompletność harmonogramu");
    } else {
      scheduleAmounts.push(row.amount);
    }
    if (row.amount !== null && -balance > row.amount) {
      row.ledgerDebt = -balance;
      row.notes.push("Dług na rachunku przekracza kwotę pozostałych rat");
    }
    row.dates = row.dates.filter((i) => i.remaining_pln > 0).sort(byDate);
    rows.push(row);
  }

  for (const loan of loans.filter((l) => l.is_active)) {
    known(loan.account_id);
    const detail = details.find((d) => d.id === loan.id && d.is_active);
    const notes: string[] = [];
    const dates = detail?.installments ?? [];
    if (!detail) incomplete = true;
    if (dates.some((i) => i.payment_ambiguous))
      notes.push("Niejednoznaczne wpłaty");
    if (
      dates.some(
        (i) =>
          i.payment_proposal && i.payment_proposal.total_pln > i.remaining_pln,
      )
    )
      notes.push("Wpłata przewyższa ratę");
    if (dates.some((i) => i.payment_match || i.payment_proposal?.token))
      notes.push("Wpłaty do potwierdzenia");
    schedule(
      {
        key: "loan:" + loan.id,
        title: loan.name,
        category: "Umowa",
        amount: detail?.remaining_pln ?? null,
        dates,
        notes,
        href:
          "/finances/loans?loan=" +
          encodeURIComponent(loan.id) +
          "#debt-details",
      },
      detail?.ledger_balance_pln ?? loan.ledger_balance_pln,
    );
  }
  for (const profile of profiles) {
    known(profile.account_id);
    const dates = profile.purchases.flatMap((p) => p.installments);
    if (
      !dates.length &&
      !profile.scheduled_remaining_pln &&
      profile.ledger_balance_pln >= 0
    )
      continue;
    schedule(
      {
        key: "allegro:" + profile.id,
        title: profile.account_name,
        category: "Allegro Pay",
        amount: profile.scheduled_remaining_pln,
        dates,
        notes: [],
        href:
          "/finances/loans?allegro=" +
          encodeURIComponent(profile.id) +
          "#debt-details",
      },
      profile.ledger_balance_pln,
    );
  }
  const scheduled = rows.flatMap((row) => row.dates).sort(byDate);
  for (const card of cards) {
    known(card.account_id);
    const detail = cardDetails.find((c) => c.account_id === card.account_id);
    const amount = detail?.debt_pln ?? card.debt_pln;
    const statement = detail?.statements
      ?.slice()
      .sort((a, b) => b.period_end.localeCompare(a.period_end))[0];
    const plans = detail?.plans.filter((p) => p.status === "active") ?? [];
    const notes: string[] = [];
    if (statement?.reconciliation_difference_pln) notes.push(statementMismatch);
    if ((detail?.overlimit_pln ?? card.overlimit_pln ?? 0) > 0)
      notes.push("Przekroczony limit");
    if (amount > 0 && !statement) notes.push("Brak terminu z wyciągu");
    if (card.configured && !detail) incomplete = true;
    if (
      !amount &&
      !plans.length &&
      !notes.length &&
      !statement?.minimum_remaining_pln
    )
      continue;
    if (
      !amount &&
      (plans.some((p) => p.remaining_principal_pln > 0) ||
        statement?.minimum_remaining_pln)
    )
      notes.push("Sprawdź rozliczenie karty");
    balances.push(amount);
    rows.push({
      key: "card:" + card.account_id,
      title: card.name,
      category: "Karta",
      amount,
      notes,
      minimum: true,
      plans,
      statementDifference: statement?.reconciliation_difference_pln,
      dates:
        statement && statement.minimum_remaining_pln > 0
          ? [
              {
                due_date: statement.due_date,
                remaining_pln: statement.minimum_remaining_pln,
              },
            ]
          : [],
      href: "/settings/finances/cards/" + encodeURIComponent(card.account_id),
    });
  }
  for (const account of accounts) {
    if (
      tracked.has(account.id) ||
      !["credit", "credit_card"].includes(account.type) ||
      !(account.balance_pln < 0)
    )
      continue;
    rows.push({
      key: "account:" + account.id,
      title: account.name,
      category: "Rachunek kredytowy",
      amount: -account.balance_pln,
      notes: ["Saldo księgowe bez aktywnego planu"],
      dates: [],
      href: "/settings/finances/loans",
    });
  }
  const allDates = rows.flatMap((row) => row.dates).sort(byDate);
  const overdue = scheduled.filter((i) => i.due_date < today);
  const planned = sum(scheduleAmounts);
  const cardDebt = sum(balances);
  const unavailable =
    incomplete || overlap || planned === null || cardDebt === null;
  const last = scheduled[scheduled.length - 1]?.due_date;
  const reasons = [
    overdue.length && "raty po terminie",
    cardDebt && "saldo karty bez daty pełnej spłaty",
    input.observations && "plany z wyciągów do weryfikacji",
    rows.some((r) => r.notes.length) && "pozycje wymagające sprawdzenia",
  ]
    .filter(Boolean)
    .join(", ");
  const forecast = !unavailable && !reasons ? last : undefined;
  rows.sort((a, b) =>
    (a.dates[0]?.due_date ?? "9999").localeCompare(
      b.dates[0]?.due_date ?? "9999",
    ),
  );
  return {
    rows,
    reasons,
    overlap,
    incomplete: unavailable,
    planned: unavailable ? null : planned,
    cardDebt: unavailable ? null : cardDebt,
    arrears: unavailable ? null : sum(overdue.map((i) => i.remaining_pln)),
    forecast,
    next: unavailable
      ? undefined
      : allDates.find((i) => i.due_date >= today)?.due_date,
    last,
  };
}
