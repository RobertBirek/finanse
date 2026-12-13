import {
  type Account,
  type PostingInput,
  type CategorySpend,
  type CategorySummary,
  type CategoryGroup,
  type CashflowStatus,
  type CashflowSuggestion,
} from "./financeTypes";

export function cashflowStatusLabel(status: CashflowStatus) {
  const labels: Record<CashflowStatus, string> = {
    due: "Zaplanowane",
    overdue: "Po terminie",
    overdue_uncertain: "Po terminie - kwota niepewna",
    matched_actual: "Zaksięgowane",
    amount_unknown: "Brak ostatniej kwoty",
    match_uncertain: "Niejednoznaczne dopasowanie płatności",
    condition_unresolved: "Warunek płatności nie jest rozstrzygnięty",
    native_currency_forecast_unsupported:
      "Kwota w walucie obcej poza prognozą PLN",
    fallback_amount_unknown: "Kwota zapasowa jest nieznana",
  };
  return labels[status];
}

export function splitAccounts(accounts: Account[]) {
  return {
    budget: accounts.filter((account) => account.is_budget_account),
    informational: accounts.filter((account) => !account.is_budget_account),
  };
}

export function budgetProgress(
  budgetAmount: number,
  spent: number,
): { percent: number; over: boolean } {
  if (budgetAmount <= 0) {
    return { percent: 0, over: false };
  }
  const raw = Math.round((spent / budgetAmount) * 1000) / 10;
  const percent = Math.max(0, Math.min(100, raw));
  return { percent, over: spent > budgetAmount };
}

export function buildCategoryTree(summary: CategorySummary): CategoryGroup[] {
  const groupsById = new Set(summary.groups.map((group) => group.category_id));
  const childrenByGroup = new Map<string, CategorySpend[]>();

  for (const category of summary.categories) {
    if (category.parent_id === null) continue;
    const children = childrenByGroup.get(category.parent_id) ?? [];
    children.push(category);
    childrenByGroup.set(category.parent_id, children);
  }

  return [
    ...summary.groups.map((group) => ({
      ...group,
      children: childrenByGroup.get(group.category_id) ?? [],
    })),
    ...summary.categories
      .filter(
        (category) =>
          category.parent_id === null && !groupsById.has(category.category_id),
      )
      .map((category) => ({ ...category, children: [] })),
  ];
}

export function parsePlnToGrosze(
  raw: string,
  allowZero = false,
): number | null {
  const normalized = raw.replace(/\s/g, "").replace(",", ".");
  if (!/^\d+(?:\.\d{1,2})?$/.test(normalized)) return null;

  const [whole, fractional = ""] = normalized.split(".");
  const grosze = Number(whole) * 100 + Number(fractional.padEnd(2, "0"));

  return Number.isSafeInteger(grosze) && (allowZero ? grosze >= 0 : grosze > 0)
    ? grosze
    : null;
}

export function buildTransactionPostings(
  input:
    | {
        type: "income" | "expense";
        accountId: string;
        categoryId: string;
        amountPlng: number;
      }
    | {
        type: "transfer";
        fromAccountId: string;
        toAccountId: string;
        amountPlng: number;
      },
): PostingInput[] {
  const base = {
    source_amount: input.amountPlng,
    source_currency: "PLN",
    base_amount_pln: input.amountPlng,
    fx_rate: 1,
    fx_rate_source: "manual",
  };

  if (input.type === "transfer") {
    return [
      {
        ...base,
        account_id: input.fromAccountId,
        category_id: null,
        direction: "debit",
      },
      {
        ...base,
        account_id: input.toAccountId,
        category_id: null,
        direction: "credit",
      },
    ];
  }

  const accountCredited = input.type === "income";
  return [
    {
      ...base,
      account_id: input.accountId,
      category_id: null,
      direction: accountCredited ? "credit" : "debit",
    },
    {
      ...base,
      account_id: null,
      category_id: input.categoryId,
      direction: accountCredited ? "debit" : "credit",
    },
  ];
}

export function canConfirmSuggestion(
  suggestion: Pick<CashflowSuggestion, "status" | "amount_pln" | "due_date">,
  todayIso: string,
): boolean {
  return (
    suggestion.due_date !== null &&
    (suggestion.status === "due" || suggestion.status === "overdue") &&
    suggestion.amount_pln !== null &&
    suggestion.amount_pln > 0 &&
    suggestion.due_date <= todayIso
  );
}
