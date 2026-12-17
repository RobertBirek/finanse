import { describe, expect, it } from "vitest";
import { debtOverview } from "./debtProjection";
import type { LoanDetail, LoanInstallment } from "../../../api/loans";
import type { AllegroProfile } from "../../../api/allegroPay";
import type { CreditCard, CardSummary } from "../../../api/creditCards";
import type { Account } from "../../../api/finance";

function due(due_date: string, remaining_pln: number) {
  return { due_date, remaining_pln } as LoanInstallment;
}
const loan = {
  id: "one",
  name: "Bank",
  is_active: true,
  account_id: "debt",
  ledger_balance_pln: -9000,
  remaining_pln: 10000,
  installments: [
    due("2027-01-03", 4000),
    due("2026-12-18", 6000),
    due("2026-11-02", 0),
  ],
} as LoanDetail;
const input = {
  today: "2026-12-18",
  loans: [loan],
  details: [loan],
  profiles: [],
  cards: [],
  cardDetails: [],
  accounts: [],
  observations: 0,
  incomplete: false,
};
const profile = {
  id: "ap",
  account_id: "ap",
  account_name: "Zakupy",
  ledger_balance_pln: -1500,
  scheduled_remaining_pln: 1500,
  purchases: [{ installments: [due("2027-02-20", 1500)] }],
} as unknown as AllegroProfile;

describe("debt overview", () => {
  it("counts outstanding installments once and takes the last scheduled day", () => {
    const result = debtOverview({
      ...input,
      loans: [loan, { ...loan, id: "old", is_active: false }],
      profiles: [profile],
      accounts: [{ id: "debt", type: "credit", balance_pln: -9000 } as Account],
    });
    expect(result).toMatchObject({
      planned: 11500,
      cardDebt: 0,
      arrears: 0,
      next: input.today,
      forecast: "2027-02-20",
    });
    expect(result.rows).toHaveLength(2);
    expect(result.rows[0].dates).toHaveLength(2);
    expect(loan.installments[0].due_date).toBe("2027-01-03");
  });
  it("does not present a contractual date as a payoff forecast with overdue installments", () => {
    expect(debtOverview({ ...input, today: "2026-12-19" })).toMatchObject({
      arrears: 6000,
      next: "2027-01-03",
      last: "2027-01-03",
      forecast: undefined,
    });
  });
  it("counts card debt separately from plans, observations and statement minimums", () => {
    const card = {
      account_id: "c",
      name: "Karta",
      debt_pln: 5000,
      configured: true,
    } as CardSummary;
    const detail = {
      ...card,
      plans: [{ status: "active", remaining_principal_pln: 3000 }],
      statements: [
        {
          period_end: "2026-11-01",
          minimum_remaining_pln: 100,
          due_date: "2026-11-20",
        },
        {
          period_end: "2026-12-01",
          minimum_remaining_pln: 200,
          due_date: "2026-12-17",
          reconciliation_difference_pln: -1,
        },
      ],
    } as unknown as CreditCard;
    const result = debtOverview({
      ...input,
      cards: [card],
      cardDetails: [detail],
      observations: 3,
    });
    expect(result).toMatchObject({
      planned: 10000,
      cardDebt: 5000,
      arrears: 0,
      forecast: undefined,
    });
    expect(result.rows[0].dates).toEqual([due("2026-12-17", 200)]);
    expect(result.rows[0].notes).toContain("Różnica między wyciągiem a księgą");
  });
  it("does not give a payoff date for unallocated debt or statement observations", () => {
    const account = {
      id: "extra",
      type: "credit",
      balance_pln: -30000,
    } as Account;
    const result = debtOverview({ ...input, accounts: [account] });
    expect(result.rows[1].amount).toBe(30000);
    expect(result.forecast).toBeUndefined();
    expect(
      debtOverview({ ...input, observations: 1 }).forecast,
    ).toBeUndefined();
  });
  it("withholds the date on an ambiguous payment or excess ledger debt", () => {
    for (const detail of [
      { ...loan, ledger_balance_pln: -10001 },
      {
        ...loan,
        installments: loan.installments.map((i) => ({
          ...i,
          payment_ambiguous: true,
        })),
      },
    ]) {
      const result = debtOverview({ ...input, details: [detail] });
      expect(result.forecast).toBeUndefined();
      expect(result.rows[0].notes.length).toBeGreaterThan(0);
    }
  });
  it("never totals overlapping or incomplete data, missing plans or unsafe amounts", () => {
    for (const change of [
      { profiles: [{ ...profile, account_id: "debt" }] },
      { incomplete: true },
      { details: [] },
      { details: [{ ...loan, installments: [], remaining_pln: 0 }] },
      { details: [{ ...loan, remaining_pln: 1 }] },
      {
        details: [
          {
            ...loan,
            remaining_pln: Number.MAX_SAFE_INTEGER,
            installments: [due("2027-01-01", Number.MAX_SAFE_INTEGER)],
          },
        ],
        profiles: [profile],
      },
    ]) {
      expect(debtOverview({ ...input, ...change })).toMatchObject({
        incomplete: true,
        planned: null,
        arrears: null,
        cardDebt: null,
        forecast: undefined,
        next: undefined,
      });
    }
  });
});
