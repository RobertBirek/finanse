import { test, expect } from "@playwright/test";
import { loanFixtures } from "./loan-fixtures";

test("prepare two schedules, require confirmation and reject changed forecast", async ({
  page,
}) => {
  const api = await loanFixtures(page);
  await page.addInitScript(
    (theme) => localStorage.setItem("advisor-theme", theme),
    page.viewportSize()!.width < 600 ? "dark" : "light",
  );
  const token = "a".repeat(64);
  const loans = ["Dom", "Auto"].map((name, i) => ({
    id: "loan-" + i,
    revision: "rev-" + i,
    name,
    option: {
      due_date: "2026-12-10",
      bank_number: 6,
      principal_pln: 100003 + i,
      months: 12,
    },
    checked: 2,
    issue: null,
  }));
  let reads = 0,
    submits = 0;
  await page.route("**/api/finance/loans/documents/links", (route) =>
    route.fulfill({
      json: [
        {
          id: "link",
          document_id: "doc",
          loan_id: "loan-1",
          name: "Umowa Auto",
          available: true,
          ordinal: null,
        },
      ],
    }),
  );
  await page.route("**/api/finance/loans/strategies/prepare", (route) => {
    reads++;
    return route.fulfill({
      json: {
        today: "2026-12-28",
        through: "2027-03-27",
        loans,
        token,
        issue: null,
      },
    });
  });
  await page.route("**/api/finance/loans/*/schedule/*/terms", (route) =>
    route.fulfill({
      json: route.request().url().includes("rev-0")
        ? { status: "current", rate_bps: 850, fee: 0 }
        : { status: "unavailable" },
    }),
  );
  await page.route("**/api/finance/loans/documents/doc/terms", (route) =>
    route.fulfill({ json: { status: "current", rate_bps: 700, fee: 125 } }),
  );
  await page.route("**/api/finance/loans/strategies/monthly", (route) => {
    expect(route.request().postDataJSON()).toEqual({
      start_month: "2026-12",
      budget: 150000,
      reserve: 10000,
      monthly_expenses: 0,
      confirmed: true,
      preparation: token,
      loans: [
        { principal: 100003, months: 12, rate_bps: 850, fee: 0 },
        { principal: 100004, months: 12, rate_bps: 700, fee: 125 },
      ],
    });
    submits++;
    if (submits === 1) {
      const base = {
        end_month: "2027-12",
        interest: 8000,
        fees: 0,
        total: 208007,
        savings: null,
        payoff: [
          { loan: 0, month: "2027-12" },
          { loan: 1, month: "2027-12" },
        ],
        first_month_extra_with_fees: 0,
        first_extra: null,
      };
      const avalanche = {
        ...base,
        interest: 7000,
        total: 207007,
        savings: 1000,
        first_month_extra_with_fees: 10000,
        first_extra: 0,
      };
      return route.fulfill({
        json: {
          issue: null,
          preview_key: "b".repeat(64),
          through: "2027-03-27",
          months: 2,
          limit: 10000,
          limiting_day: null,
          choice: "avalanche",
          interest_saved: 1000,
          plans: { baseline: base, avalanche, snowball: base },
          payments: [{ month: "2027-01", loan: 0, principal: 10000, fee: 0 }],
        },
      });
    }
    return route.fulfill({ status: 409, json: { detail: "stale" } });
  });
  let saves = 0;
  await page.route("**/api/finance/loans/strategies/tracking", (route) => {
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      expect(body.preview_key).toBe("b".repeat(64));
      expect(body.scenario.preparation).toBe(token);
      expect(body.request_id).toBeTruthy();
      expect(body).not.toHaveProperty("payments");
      saves++;
      return route.fulfill({ json: "p" });
    }
    return route.fulfill({
      json: [
        {
          id: "p",
          strategy: "avalanche",
          archived: false,
          version: 1,
          start_month: "2026-12-01",
          planned: 10000,
          credited: 0,
          goals: [
            {
              id: "g",
              loan_id: "loan-0",
              month: "2027-01-01",
              principal: 10000,
              confirmed: 0,
              fee: 0,
              status: "future",
              changed: false,
              name: "Dom",
            },
          ],
        },
      ],
    });
  });
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ hasText: "Porównaj strategie spłaty" });
  await panel.locator("summary").click();
  expect(reads).toBe(0);
  await panel
    .getByRole("button", { name: "Przygotuj mój plan spłaty" })
    .press("Enter");
  await expect(
    panel.getByRole("listitem").filter({ hasText: "Dom · Raty zgodne" }),
  ).toBeVisible();
  const first = panel.getByRole("group", { name: "Kredyt 1" });
  const second = panel.getByRole("group", { name: "Kredyt 2" });
  await expect(first.getByLabel("Kapitał po racie")).toHaveValue("1000.03");
  await expect(first.getByLabel("Stopa roczna")).toHaveValue("8,50");
  await expect(first.getByRole("combobox")).toBeDisabled();
  await expect(second.getByLabel("Prowizja")).toHaveValue("1,25");
  await expect(second).toContainText("Umowa Auto");
  await panel.getByLabel("Budżet miesięczny").fill("1500");
  await panel.getByLabel("Bufor przy").fill("100");
  await panel.getByLabel("Miesięczne wydatki").fill("0");
  await second.getByRole("checkbox").check();
  await panel.getByText("Porównaj spłaty").click();
  expect(submits).toBe(0);
  await panel.getByLabel("Potwierdzam kapitały").check();
  await panel.getByText("Porównaj spłaty").click();
  const result = panel.getByRole("region", { name: "Plan nadpłat" });
  await expect(result).toContainText("Dom · nadpłata 100,00");
  expect(saves).toBe(0);
  await panel.getByText("Zapisz plan do monitorowania").click();
  const tracked = page.getByRole("region", { name: "Realizacja planu" });
  await expect(tracked).toContainText("Zaplanowano");
  await expect(tracked.getByText("Potwierdź nadpłatę")).toHaveCount(0);
  expect(saves).toBe(1);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await panel.getByText("Porównaj spłaty").click();
  await expect(result).toHaveCount(0);
  await expect(panel.getByRole("alert")).toContainText(
    "Dane planu uległy zmianie",
  );
  await expect(first).toHaveCount(0);
  await panel.getByText("Wróć do trybu ręcznego").click();
  await expect(first.getByLabel("Kapitał po racie")).toHaveValue("");
  expect(submits).toBe(2);
  api.assertLoanClean();
});

test("incomplete portfolio cannot silently drop a loan", async ({ page }) => {
  const api = await loanFixtures(page);
  await page.route("**/api/finance/loans/strategies/prepare", (route) =>
    route.fulfill({
      json: {
        today: "2026-12-28",
        through: "2027-03-27",
        loans: [{ id: "x", name: "Auto", issue: "duplicate" }],
        issue: "review",
        token: null,
      },
    }),
  );
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ hasText: "Porównaj strategie spłaty" });
  await panel.locator("summary").click();
  await panel.getByText("Przygotuj mój plan spłaty").click();
  await expect(panel.getByRole("alert")).toContainText("Uzgodnij");
  await expect(panel).toContainText("Możliwy duplikat");
  await expect(panel.getByText("Porównaj spłaty")).toHaveCount(0);
  api.assertLoanClean();
});
