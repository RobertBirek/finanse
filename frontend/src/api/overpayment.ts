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
export type Comparison = {
  as_of: string;
  baseline: Scenario;
  lower: Scenario;
  shorter: Scenario;
};

export async function previewOverpayment(
  input: {
    as_of: string;
    principal: number;
    months: number;
    rate_bps: number;
    extra: number;
    fee: number;
    change_after: number | null;
    new_rate_bps: number | null;
  },
  signal: AbortSignal,
) {
  return (
    await api.post<Comparison>("/finance/loans/overpayment/preview", input, {
      signal,
    })
  ).data;
}
