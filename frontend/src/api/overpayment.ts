import api from "../lib/api";

export type Scenario = {
  first: number;
  last: number;
  months: number;
  interest: number;
  total: number;
  savings: number;
  after_change: number | null;
};
export type Liquidity = { next_payday: string } & (
  | { reason: "outside_cycle" | "excluded" | "incomplete" | "out_of_range" }
  | {
      limit_pln: number;
      minimum_pln: number;
      minimum_date: string;
      before_payday_pln: number;
      reserve_gap_pln: number;
      first_breach: string | null;
    }
);

export type Comparison = {
  liquidity?: Liquidity;
  as_of: string;
  baseline: Scenario;
  lower: Scenario;
  shorter: Scenario;
};

export async function previewOverpayment(
  input: {
    as_of: string;
    principal: number;
    reserve?: number;
    months: number;
    rate_bps: number;
    extra: number;
    fee: number;
    change_after: number | null;
    new_rate_bps: number | null;
  },
  signal: AbortSignal,
) {
  const mode = input.reserve === undefined ? "preview" : "liquidity";
  return (
    await api.post<Comparison>(`/finance/loans/overpayment/${mode}`, input, {
      signal,
    })
  ).data;
}
