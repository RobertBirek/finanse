import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { SubscriptionReview } from "../../api/bankImports";
import { SubscriptionSignals } from "./SubscriptionSignals";

const series: SubscriptionReview = {
  account_id: "one",
  merchant: "service",
  currency: "PLN",
  possible_billing_currency: "EUR",
  charges: [1000, 1000, 1110].map((amount, index) => ({
    amount,
    day: `2026-0${index + 1}-08`,
    statement: index === 2,
  })),
  expected: "2026-04-08",
  status: "not_seen",
  schedule: "Service",
  multiple_schedules: false,
};
it("separates converted costs from prices and missing history from unpaid bills", () => {
  render(
    <SubscriptionSignals
      accounts={[{ id: "one", name: "Konto" }]}
      items={[series]}
    />,
  );
  expect(screen.getByText(/Zmiana obciążenia/).textContent).toContain(
    "+1,10 PLN",
  );
  expect(screen.getByText(/Możliwa waluta usługi/).textContent).toContain(
    "EUR",
  );
  expect(screen.getByText(/Brak w historii/)).toBeTruthy();
  expect(screen.getByText(/Pasujący harmonogram/)).toBeTruthy();
  expect(screen.getByText(/2026-03-08 · wyciąg/)).toBeTruthy();
  expect(screen.queryByText(/Możliwa zmiana ceny/)).toBeNull();
});
it("flags a new charge after stable payments and avoids ambiguous links", () => {
  render(
    <SubscriptionSignals
      accounts={[]}
      items={[
        {
          ...series,
          possible_billing_currency: null,
          multiple_schedules: true,
          schedule: null,
          status: "ambiguous",
        },
      ]}
    />,
  );
  expect(screen.getByText(/Możliwa zmiana ceny/)).toBeTruthy();
  expect(screen.getByText(/kilka harmonogramów/)).toBeTruthy();
  expect(screen.queryByText(/Pasujący harmonogram/)).toBeNull();
});
