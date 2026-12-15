import { fireEvent, render, screen } from "@testing-library/react";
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

it("filters schedule matches independently of payment status and keeps the original list", () => {
  const items = [
    series,
    { ...series, merchant: "other", schedule: null },
    { ...series, merchant: "third", schedule: null, multiple_schedules: true },
  ];
  render(<SubscriptionSignals accounts={[]} items={items} />);
  const filter = screen.getByRole("combobox", {
    name: "Dopasowanie harmonogramu",
  });
  const choose = (value: string) =>
    fireEvent.change(filter, { target: { value } });
  expect(screen.getAllByRole("article")).toHaveLength(3);
  choose("missing");
  expect(screen.getAllByRole("article")).toHaveLength(1);
  expect(screen.getByText(/Nie znaleziono pasującego/)).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain("1 z 3");
  choose("multiple");
  expect(screen.getAllByRole("article")).toHaveLength(1);
  expect(screen.getByText(/kilka harmonogramów/)).toBeTruthy();
  choose("single");
  expect(screen.getAllByRole("article")).toHaveLength(1);
  expect(screen.getByText(/Pasujący harmonogram: Service/)).toBeTruthy();
  choose("all");
  expect(screen.getAllByRole("article")).toHaveLength(3);
});

it("allows resetting a filter with no results", () => {
  render(<SubscriptionSignals accounts={[]} items={[series]} />);
  const filter = screen.getByRole("combobox");
  fireEvent.change(filter, { target: { value: "missing" } });
  expect(screen.queryByRole("article")).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("Brak subskrypcji");
  fireEvent.change(filter, { target: { value: "all" } });
  expect(screen.getByRole("article")).toBeTruthy();
});
