import { test, expect } from "@playwright/test";
import { loanFixtures } from "./loan-fixtures";

test("portfolio priorities, isolation and shortfall", async ({ page }) => {
  const api = await loanFixtures(page, { importedSchedule: true });
  let hits = 0;
  await page.route("**/api/finance/loans/strategies/*", async (route) => {
    const body = route.request().postDataJSON();
    hits++;
    expect(route.request().url()).toMatch(
      hits === 1 ? /strategies\/liquidity$/ : /strategies\/preview$/,
    );
    expect(body).toEqual({
      ...(hits === 1 ? { reserve: 20000 } : {}),
      start_month: "2030-01",
      budget: hits === 1 ? 150000 : 0,
      loans: [
        { principal: 1000003, months: 12, rate_bps: 800, fee: 0 },
        { principal: 200000, months: 10, rate_bps: 0, fee: 500 },
      ],
    });
    const short = { month: "2030-02", missing: 106989 };
    await route.fulfill({
      json:
        hits === 1
          ? {
              funding: {
                available: 30000,
                next_payday: "2030-01-10",
                avalanche_gap: 13011,
                snowball_gap: 13011,
              },
              baseline: {
                end_month: "2031-01",
                interest: 43862,
                fees: 0,
                total: 1243865,
                savings: null,
                payoff: [
                  { loan: 1, month: "2030-11" },
                  { loan: 0, month: "2031-01" },
                ],
                first_month_extra_with_fees: 0,
                first_extra: null,
              },
              avalanche: {
                end_month: "2030-10",
                interest: 30002,
                fees: 1000,
                total: 1231005,
                savings: 12860,
                payoff: [
                  { loan: 0, month: "2030-09" },
                  { loan: 1, month: "2030-10" },
                ],
                first_month_extra_with_fees: 43011,
                first_extra: 0,
              },
              snowball: {
                end_month: "2030-10",
                interest: 34483,
                fees: 1500,
                total: 1235986,
                savings: 7879,
                payoff: [
                  { loan: 1, month: "2030-05" },
                  { loan: 0, month: "2030-10" },
                ],
                first_month_extra_with_fees: 43011,
                first_extra: 1,
              },
            }
          : { baseline: short, avalanche: short, snowball: short },
    });
  });
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ hasText: "Porównaj strategie spłaty" });
  await panel.locator("summary").click();
  await panel.getByText("Dodaj kredyt").click();
  await panel.getByText("Usuń kredyt 3").click();
  await panel.getByLabel("Miesiąc ostatniej").fill("2030-01");
  const budget = panel.getByLabel("Budżet miesięczny");
  await budget.fill("1500");
  const buffer = panel.getByLabel("Bufor przy odkładaniu");
  await buffer.fill("200");
  const first = panel.getByRole("group", { name: "Kredyt 1" });
  const second = panel.getByRole("group", { name: "Kredyt 2" });
  await first.getByRole("combobox").selectOption({ index: 1 });
  await expect(first.getByLabel("Kapitał po racie")).toHaveValue("10000.03");
  await expect(second.getByRole("option").last()).toHaveJSProperty(
    "disabled",
    true,
  );
  await expect(first.getByLabel("Stopa roczna")).toHaveValue("8,00");
  await expect(first.getByLabel("Prowizja")).toHaveValue("0,00");
  await second.getByLabel("Nazwa").fill("Raty");
  await second.getByLabel("Kapitał po racie").fill("2000");
  await second.getByLabel("Pozostałe raty").fill("10");
  await second.getByLabel("Stopa roczna").fill("0");
  await second.getByLabel("Prowizja").fill("5,00");
  const submit = panel.getByText("Porównaj spłaty");
  await submit.click();
  expect(hits).toBe(0);
  await panel.getByRole("checkbox").check();
  await submit.click();
  const result = panel.getByRole("region", { name: "Wyniki porównania" });
  await expect(result).toContainText("128,60");
  await expect(result).toContainText("78,79");
  await expect(result).toContainText("Pierwsza nadpłata · Raty");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await expect(
    result.getByText(/Do zachowania bufora zabraknie 130,11/),
  ).toHaveCount(2);
  await buffer.clear();
  await expect(result).toHaveCount(0);
  await budget.fill("0");
  await expect(result).toHaveCount(0);
  await submit.click();
  await expect(result.getByText(/zabraknie/)).toHaveCount(3);
  await expect(result).not.toContainText("Koniec spłaty");
  await panel.getByLabel("Miesiąc ostatniej").fill("2030-02");
  await expect(result).toHaveCount(0);
  await expect(first.getByLabel("Kapitał po racie")).toHaveValue("");
  await panel.getByText("Wyczyść porównanie").click();
  await expect(budget).toHaveValue("");
  await expect(second.getByLabel("Nazwa")).toHaveValue("");
  expect(hits).toBe(2);
  api.assertLoanClean();
});

test("agreement hints stay in the selected strategy row", async ({ page }) => {
  const fixtures = await loanFixtures(page, { importedSchedule: true });
  await page.route("**/api/documents?**", (route) =>
    route.fulfill({
      json: [
        {
          id: "agreement",
          original_name: "agreement.pdf",
          mime_type: "application/pdf",
          created_at: "2026-01-02T00:00:00Z",
          status: "done",
        },
      ],
    }),
  );
  await page.route("**/api/finance/loans/documents/agreement/terms", (route) =>
    route.fulfill({
      json: { status: "current", rate_bps: 625, fee: null, fee_conflict: true },
    }),
  );
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ hasText: "Porównaj strategie spłaty" });
  await panel.locator("summary").click();
  await panel.getByLabel("Miesiąc ostatniej").fill("2030-01");
  const first = panel.getByRole("group", { name: "Kredyt 1" });
  const second = panel.getByRole("group", { name: "Kredyt 2" });
  await first.getByRole("combobox").selectOption({ index: 1 });
  await expect(first.getByLabel("Stopa roczna")).toHaveValue("8,00");
  await second.getByLabel("Stopa roczna").fill("3");
  await first.getByText("Odczytaj umowę lub aneks").click();
  const file = first.getByLabel("Umowa lub aneks");
  await file.selectOption("agreement");
  await expect(first.getByLabel("Stopa roczna")).toHaveValue("6,25");
  await expect(first.getByLabel("Prowizja")).toHaveValue("");
  await expect(second.getByLabel("Stopa roczna")).toHaveValue("3");
  await file.selectOption("");
  await expect(first.getByLabel("Stopa roczna")).toHaveValue("8,00");
  await expect(first.getByLabel("Prowizja")).toHaveValue("0,00");
  fixtures.assertLoanClean();
});

test("monthly forecast needs fresh confirmation and hides stale payments", async ({
  page,
}) => {
  const api = await loanFixtures(page, { importedSchedule: true });
  let hits = 0;
  await page.route("**/api/finance/loans/strategies/monthly", async (route) => {
    const body = route.request().postDataJSON();
    expect(body).toMatchObject({
      confirmed: true,
      budget: 150000,
      reserve: 20000,
      monthly_expenses: hits ? 12500 : 10001,
    });
    hits++;
    const baseline = {
      end_month: "2031-02",
      interest: 10000,
      fees: 0,
      total: 1210000,
      savings: null,
      payoff: [
        { loan: 1, month: "2031-01" },
        { loan: 0, month: "2031-02" },
      ],
      first_month_extra_with_fees: 0,
      first_extra: null,
    };
    const avalanche = {
      ...baseline,
      interest: 8000,
      fees: 500,
      total: 1208500,
      savings: 1500,
      first_month_extra_with_fees: 20500,
      first_extra: 0,
    };
    await route.fulfill({
      json:
        hits === 1
          ? {
              issue: null,
              through: "2030-03-15",
              months: 2,
              limit: 20500,
              limiting_day: "2030-03-10",
              plans: { baseline, avalanche, snowball: baseline },
              choice: "avalanche",
              interest_saved: 2000,
              payments: [
                { month: "2030-01", loan: 0, principal: 20000, fee: 500 },
              ],
            }
          : { issue: "excluded", plans: null },
    });
  });
  await page.addInitScript(
    (theme) => localStorage.setItem("advisor-theme", theme),
    page.viewportSize()!.width < 600 ? "dark" : "light",
  );
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ hasText: "Porównaj strategie spłaty" });
  await panel.locator("summary").click();
  await panel.getByText("Planuj nadpłaty z prognozą").click();
  await panel.getByLabel("Budżet miesięczny").fill("1500");
  await panel.getByLabel("Bufor przy odkładaniu").fill("200");
  const expenses = panel.getByLabel("Miesięczne wydatki");
  await expenses.fill("100,01");
  for (const i of [1, 2]) {
    const row = panel.getByRole("group", { name: "Kredyt " + i });
    await row.getByLabel("Kapitał po racie").fill(i === 1 ? "10000" : "2000");
    await row.getByLabel("Pozostałe raty").fill("12");
    await row.getByLabel("Stopa roczna").fill(i === 1 ? "8" : "0");
    await row.getByLabel("Prowizja").fill("5");
  }
  const confirm = panel.getByLabel("Potwierdzam kapitały");
  const submit = panel.getByText("Porównaj spłaty");
  await submit.click();
  expect(hits).toBe(0);
  await confirm.press("Space");
  await submit.click();
  const result = panel.getByRole("region", { name: "Plan nadpłat" });
  await expect(result).toContainText("Najniższy koszt · Lawina");
  await expect(result).toContainText("po prowizjach 15,00");
  await expect(result).toContainText(
    "Kredyt 1 · nadpłata 200,00 zł + prowizja 5,00",
  );
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await expenses.fill("125");
  await expect(result).toHaveCount(0);
  await expect(confirm).not.toBeChecked();
  await confirm.check();
  await submit.click();
  await expect(panel.getByRole("alert")).toContainText(
    "pomija część zobowiązań",
  );
  await expect(result).toHaveCount(0);
  await panel.getByText("Wyczyść porównanie").click();
  await expect(expenses).toHaveCount(0);
  expect(hits).toBe(2);
  api.assertLoanClean();
});
