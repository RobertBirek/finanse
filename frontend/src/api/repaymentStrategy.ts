import api from "../lib/api";

export type Debt = {
  principal: number;
  months: number;
  rate_bps: number;
  fee: number;
};
export type Outcome =
  | { month: string; missing: number }
  | {
      end_month: string;
      interest: number;
      fees: number;
      total: number;
      savings: number | null;
      first_month_extra_with_fees: number;
      first_extra: number | null;
      payoff: { loan: number; month: string }[];
    };
export type Strategies = Record<
  "baseline" | "avalanche" | "snowball",
  Outcome
> & {
  funding?: {
    next_payday: string;
    available: number | null;
    avalanche_gap: number | null;
    snowball_gap: number | null;
  };
};

export async function previewStrategies(
  input: {
    start_month: string;
    budget: number;
    reserve?: number;
    loans: Debt[];
  },
  signal: AbortSignal,
) {
  return (
    await api.post<Strategies>(
      input.reserve === undefined
        ? "/finance/loans/strategies/preview"
        : "/finance/loans/strategies/liquidity",
      input,
      {
        signal,
      },
    )
  ).data;
}

export type MonthlyPlan = {
  preview_key?: string | null;
  issue: "month" | "incomplete" | "excluded" | "reserve" | "shortfall" | null;
  through: string | null;
  limiting_day: string | null;
  months: number;
  limit: number | null;
  plans: Strategies | null;
  choice: "baseline" | "avalanche" | "snowball" | null;
  interest_saved: number | null;
  payments: { month: string; loan: number; principal: number; fee: number }[];
};

export async function previewMonthly(
  input: {
    start_month: string;
    budget: number;
    loans: Debt[];
    reserve: number;
    monthly_expenses: number;
    confirmed: boolean;
    preparation?: string;
  },
  signal: AbortSignal,
) {
  return (
    await api.post<MonthlyPlan>("/finance/loans/strategies/monthly", input, {
      signal,
    })
  ).data;
}

export type Preparation = {
  today: string;
  through: string;
  token: string | null;
  issue: "incomplete" | "excluded" | "review" | "few" | "many" | null;
  loans: {
    id: string;
    name: string;
    revision: string | null;
    option: import("./loans").OverpaymentOption | null;
    checked: number;
    issue:
      | "schedule"
      | "partial"
      | "advance"
      | "unpaid"
      | "forecast"
      | "duplicate"
      | "account"
      | "settled"
      | null;
  }[];
};

export async function preparePlan(signal: AbortSignal) {
  return (
    await api.get<Preparation>("/finance/loans/strategies/prepare", { signal })
  ).data;
}
