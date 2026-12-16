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
      first_extra: number | null;
      payoff: { loan: number; month: string }[];
    };
export type Strategies = Record<"baseline" | "avalanche" | "snowball", Outcome>;

export async function previewStrategies(
  input: { start_month: string; budget: number; loans: Debt[] },
  signal: AbortSignal,
) {
  return (
    await api.post<Strategies>("/finance/loans/strategies/preview", input, {
      signal,
    })
  ).data;
}
