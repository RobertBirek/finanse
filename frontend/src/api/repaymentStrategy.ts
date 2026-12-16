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
