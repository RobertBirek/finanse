import { expect, test } from "@playwright/test";
import { fixtures } from "./fixtures";

test("simulator uses an editable reference rate and shows incomplete coverage", async ({
  page,
}) => {
  const api = await fixtures(page);
  let input: Record<string, unknown> | undefined;
  await page.route("**/api/finance/cashflow/reference-rate/EUR", (route) =>
    route.fulfill({
      json: {
        currency: "EUR",
        rate: "4.25",
        effective_date: "2026-11-30",
        source: "nbp",
      },
    }),
  );
  await page.route("**/api/finance/cashflow/scenario", (route) => {
    input = route.request().postDataJSON();
    return route.fulfill({
      json: {
        baseline_minimum: { date: "2026-12-01", projected_balance_pln: 10000 },
        scenario_minimum: { date: "2026-12-01", projected_balance_pln: 5000 },
        first_negative_date: null,
        opening_balance_negative: false,
        next_payday: "2026-12-10",
        forecast_start: "2026-12-01",
        forecast_end: "2026-12-05",
        excluded_obligation_reasons: ["recurring_amount_unknown"],
        covers_day_before_payday: false,
        installments_outside_forecast: 1,
      },
    });
  });
  await page.goto("/finances/cashflow");
  const summary = page.getByText("Symulator wydatku i rat");
  await summary.focus();
  await page.keyboard.press("Enter");
  await page.getByLabel("Data pierwszej raty").fill("2026-12-01");
  await page.getByLabel("Kwota", { exact: true }).fill("10,01");
  await page.getByLabel("Waluta").selectOption("EUR");
  await expect(page.getByText(/2026-11-30/)).toBeVisible();
  await page.getByRole("button", { name: "Użyj kursu" }).click();
  await page.getByLabel("Kurs EUR/PLN").fill("4,3");
  await page.getByLabel("Liczba rat").fill("2");
  await page.getByLabel("Prowizja (PLN)").fill("1,25");
  await page.getByRole("button", { name: "Oblicz wariant" }).click();
  await expect(
    page.getByText(/Poza horyzontem prognozy pozostaje rat: 1/),
  ).toBeVisible();
  await expect(
    page.getByText(/Prognoza pomija część zobowiązań/),
  ).toBeVisible();
  expect(input).toMatchObject({
    amount_minor: 1001,
    currency: "EUR",
    fx_rate: "4.3",
    installments: 2,
    fee_pln_minor: 125,
  });
  api.assertClean();
});

test("ambiguous occurrence links one selected transaction", async ({
  page,
}) => {
  const api = await fixtures(page);
  let linked = false;
  await page.route("**/api/finance/cashflow/forecast", (route) =>
    route.fulfill({
      json: {
        last_payday: "2026-02-10",
        next_payday: "2026-03-10",
        opening_balance_pln: 10000,
        projected_balance_before_next_payday_pln: 10000,
        lowest_balance_pln: 10000,
        safe_daily_limit_pln: null,
        days: [{ date: "2026-03-01", projected_balance_pln: 10000 }],
        budgets: { total_budget_pln: 0, total_spent_pln: 0, remaining_pln: 0 },
        suggestions: [
          {
            source: "recurring",
            source_key: "recurring:item:2026-02-28",
            scheduled_item_id: "item",
            financial_document_id: null,
            name: "Czynsz",
            type: "expense",
            due_date: "2026-02-28",
            amount_pln: 4000,
            status: linked ? "matched_actual" : "match_uncertain",
            included_in_forecast: false,
            actual_transaction_id: linked ? "tx" : null,
            resolution: linked ? "linked" : null,
            exclusion_reasons: [],
          },
        ],
      },
    }),
  );
  await page.route(
    "**/api/finance/scheduled-items/item/occurrences/2026-02-28/candidates",
    (route) =>
      route.fulfill({
        json: [
          {
            transaction_id: "tx",
            date: "2026-02-27",
            description: "Przelew czynsz",
            amount_pln: 4000,
          },
        ],
      }),
  );
  await page.route(
    "**/api/finance/scheduled-items/item/occurrences/2026-02-28/resolution",
    (route) => {
      expect(route.request().postDataJSON()).toEqual({
        decision: "linked",
        transaction_id: "tx",
      });
      linked = true;
      return route.fulfill({ status: 204 });
    },
  );
  await page.goto("/finances/cashflow");
  await page.getByRole("button", { name: "Rozstrzygnij" }).click();
  await page.getByRole("button", { name: /Przelew czynsz/ }).click();
  await expect(page.getByText("Powiązano z transakcją")).toBeVisible();
  api.assertClean();
});
