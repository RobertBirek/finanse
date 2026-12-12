import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { account, fixtures, transaction } from "./fixtures";

test("selected month survives reload, drilldown Back and finance menu navigation", async ({
  page,
}) => {
  const api = await fixtures(page);
  await page.route("**/api/finance/category-summary?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    return route.fulfill({
      json: {
        month: Number(query.get("month")),
        year: Number(query.get("year")),
        groups: [],
        categories: [],
        tree: [
          {
            category_id: "home",
            name: "Dom",
            parent_id: null,
            is_active: true,
            direct_total_pln: 10000,
            total_pln: 10000,
            children: [],
          },
        ],
      },
    });
  });
  await page.goto("/finances/reports?month=9&year=2026");
  const picker = page.getByRole("group", { name: "Miesiąc raportowania" });
  const visibleMonth = (month: string) =>
    picker.getByText(month, { exact: true });
  await expect(visibleMonth("wrzesień 2026")).toBeVisible();
  await picker.getByRole("button", { name: "Poprzedni miesiąc" }).click();
  await expect(visibleMonth("sierpień 2026")).toBeVisible();
  await page.reload();
  await expect(visibleMonth("sierpień 2026")).toBeVisible();
  await page.getByRole("link", { name: "Dom", exact: true }).click();
  await expect(page).toHaveURL(/date_from=2026-08-01/);
  await expect
    .poll(() => api.searches.at(-1)?.get("date_basis"))
    .toBe("purchase");
  await expect(page.getByText(/według daty zakupu/i)).toBeVisible();
  await page.goBack();
  await expect(visibleMonth("sierpień 2026")).toBeVisible();
  const menuTrigger = page.getByRole("button", {
    name: "Otwórz menu aplikacji",
  });
  for (const label of ["Budżet", "Przegląd", "Raporty"]) {
    if (await menuTrigger.isVisible()) await menuTrigger.click();
    await page
      .getByRole("navigation", { name: "Widoki finansów" })
      .getByRole("link", { name: label, exact: true })
      .click();
    await expect(visibleMonth("sierpień 2026")).toBeVisible();
  }
  expect(api.mutations).toEqual([]);
  api.assertClean();
});

test("overview actions remain available while the monthly summary fails", async ({
  page,
}) => {
  const api = await fixtures(page, { todayError: true });
  await page.goto("/finances?month=9&year=2026");
  await expect(
    page.getByText("Nie udało się pobrać podsumowania finansowego."),
  ).toBeVisible();
  await expect(page.getByLabel("Saldo aktywnych kont")).toContainText(
    "543,21 PLN",
  );
  await page.getByRole("button", { name: "Wydatek", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "Dodaj transakcję" }),
  ).toBeVisible();
  await expect(page).toHaveURL(/month=9&year=2026&create=expense/);
  expect(api.mutations).toEqual([]);
  api.assertClean();
});

test("overview prioritizes exceeded limits and explains the forecast and account movements", async ({
  page,
}) => {
  const api = await fixtures(page);
  const budget = (name: string, spent: number, limit: number) => ({
    category_id: name,
    name,
    spent_pln: spent,
    budget_amount_pln: limit,
    remaining_pln: limit - spent,
  });
  await page.route("**/api/finance/budget-status?*", (route) =>
    route.fulfill({
      json: {
        items: [
          budget("Auta", 300, 1000),
          budget("Dom", 1100, 1000),
          budget("Prąd", 2000, 1000),
          budget("Ubrania", 800, 1000),
        ],
        remaining_pln: -200,
      },
    }),
  );
  await page.route("**/api/finance/cashflow/forecast", (route) =>
    route.fulfill({
      json: {
        next_payday: "2026-11-28",
        projected_balance_before_next_payday_pln: 76000,
        safe_daily_limit_pln: 0,
        lowest_balance_before_payday: {
          date: "2026-11-21",
          projected_balance_pln: -5000,
        },
        days: [
          { date: "2026-11-20", projected_balance_pln: 100000 },
          { date: "2026-11-21", projected_balance_pln: -5000 },
          { date: "2026-11-27", projected_balance_pln: 76000 },
          { date: "2026-11-29", projected_balance_pln: 120000 },
        ],
      },
    }),
  );
  const pln = {
    ...transaction.postings[0],
    account_id: "konto-pln",
    source_currency: "PLN",
    source_amount: 11000,
  };
  const eur = { ...transaction.postings[0], source_amount: 2500 };
  await page.route("**/api/finance/accounts", (route) =>
    route.fulfill({
      json: [
        account,
        { ...account, id: pln.account_id, name: "Konto PLN", currency: "PLN" },
      ],
    }),
  );
  await page.route("**/api/finance/transactions?limit=5", (route) =>
    route.fulfill({
      json: [
        {
          ...transaction,
          description: "Wymiana na EUR",
          type: "exchange",
          postings: [
            { ...eur, direction: "credit" },
            { ...pln, direction: "debit" },
          ],
        },
        {
          ...transaction,
          id: "transfer",
          description: "Wymiana na PLN",
          type: "exchange",
          postings: [
            { ...pln, direction: "credit" },
            { ...eur, direction: "debit" },
          ],
        },
      ],
    }),
  );
  await page.goto("/finances?month=11&year=2026");
  await expect(
    page.locator(".finance-budget-preview > span:first-child"),
  ).toHaveText(["Prąd", "Dom", "Ubrania"]);
  await expect(page.getByText("Przekroczono o 10,00 PLN")).toBeVisible();
  const chart = page.locator(".finance-forecast-chart");
  await expect(chart.getByText("27.11.2026")).toBeVisible();
  await expect(chart.getByText("29.11.2026")).toHaveCount(0);
  await expect(
    page.getByText("Najniższe saldo do wypłaty", { exact: false }),
  ).toContainText("-50,00 PLN · 21.11.2026");
  await expect(
    page.getByRole("link", { name: /Wymiana na EUR/ }),
  ).toContainText("Konto PLN → Eurokonto");
  await expect(
    page.getByRole("link", { name: /Wymiana na EUR/ }),
  ).toContainText("−110,00 PLN → +25,00 EUR");
  await expect(
    page.getByRole("link", { name: /Wymiana na PLN/ }),
  ).toContainText("−25,00 EUR → +110,00 PLN");
  expect(api.mutations).toEqual([]);
  api.assertClean();
});

test("mobile finance navigation works with the keyboard and keeps long balances inside the card", async ({
  page,
}) => {
  const api = await fixtures(page);
  await page.setViewportSize({ width: 320, height: 850 });
  await page.route("**/api/finance/accounts", (route) =>
    route.fulfill({
      json: [
        { ...account, balance_pln: 123 },
        {
          ...account,
          id: "other-account",
          is_budget_account: false,
          balance_pln: 999999999999876,
        },
      ],
    }),
  );
  await page.route("**/api/finance/summary?*", (route) =>
    route.fulfill({
      json: {
        balance_all_pln: 999999999999999,
        balance_budget_pln: 123,
        income_total_pln: 999999999999999,
        expense_total_pln: 1,
      },
    }),
  );
  await page.goto("/finances?month=9&year=2026");
  const balance = page.getByLabel("Saldo aktywnych kont");
  await expect(balance).toBeVisible();
  expect(
    await balance.evaluate(
      (element) => element.scrollWidth <= element.clientWidth,
    ),
  ).toBe(true);
  const menu = page.getByRole("button", { name: "Otwórz menu aplikacji" });
  const drawer = page.getByRole("dialog", { name: "Menu aplikacji" });
  const people = drawer.getByRole("link", { name: "Osoby" });
  await expect(people).toBeHidden();
  await menu.focus();
  await page.keyboard.press("Enter");
  await expect(drawer).toBeVisible();
  await expect(people).toBeVisible();
  await people.focus();
  await page.keyboard.press("Escape");
  await expect(menu).toBeFocused();
  await expect(people).toBeHidden();
  await page.getByRole("button", { name: "Budżetowe" }).click();
  await expect(page.getByLabel("Saldo kont budżetowych")).toContainText(
    "1,23 PLN",
  );
  expect(api.mutations).toEqual([]);
  api.assertClean();
});

for (const theme of ["light", "dark"]) {
  test(`archived account contrast in ${theme} theme`, async ({ page }) => {
    const api = await fixtures(page);
    await page.addInitScript(
      (value) => localStorage.setItem("advisor-theme", value),
      theme,
    );
    await page.route("**/api/finance/accounts", (route) =>
      route.fulfill({
        json: [
          { ...account, balance_source: 12345 },
          {
            ...account,
            id: "archived",
            name: "Archiwalne konto",
            is_active: false,
            balance_source: 0,
            iban: "DE89370400440532013000",
          },
        ],
      }),
    );
    await page.goto("/settings/finances/accounts");
    await expect(
      page.getByText("Archiwalne konto", { exact: true }),
    ).toBeVisible();
    await page.waitForLoadState("networkidle");
    const scan = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    expect(scan.violations).toEqual([]);
    expect(api.mutations).toEqual([]);
    api.assertClean();
  });
}

for (const mode of ["success", "denied", "unavailable"] as const) {
  test(`IBAN clipboard ${mode} gives accessible feedback without errors`, async ({
    page,
  }) => {
    const api = await fixtures(page);
    await page.addInitScript((value) => {
      Object.defineProperty(navigator, "clipboard", {
        configurable: true,
        value:
          value === "unavailable"
            ? undefined
            : {
                writeText: () =>
                  value === "denied"
                    ? Promise.reject(
                        new DOMException("Denied", "NotAllowedError"),
                      )
                    : Promise.resolve(),
              },
      });
    }, mode);
    await page.route("**/api/finance/accounts", (route) =>
      route.fulfill({
        json: [
          { ...account, balance_source: 12345, iban: "DE89370400440532013000" },
        ],
      }),
    );
    await page.goto("/settings/finances/accounts");
    await page.getByRole("button", { name: "Kopiuj", exact: true }).click();
    await expect(page.getByRole("status")).toContainText(
      mode === "success" ? /skopiowan/i : /ręczni/i,
    );
    if (mode !== "success") {
      const manual = page.getByRole("textbox", {
        name: "Numer rachunku do ręcznego skopiowania",
      });
      await expect(manual).toHaveValue("DE89370400440532013000");
      await manual.focus();
      expect(
        await manual.evaluate(
          (element: HTMLInputElement) =>
            element.selectionEnd! - element.selectionStart!,
        ),
      ).toBe(22);
    }
    expect(api.mutations).toEqual([]);
    api.assertClean();
  });
}

test("overview discovers recurring expenses on demand and opens an editable draft", async ({
  page,
}) => {
  const api = await fixtures(page);
  await page.route("**/api/finance/accounts", (route) =>
    route.fulfill({
      json: [{ ...account, name: "Konto testowe", currency: "PLN" }],
    }),
  );
  const submissions: unknown[] = [];
  await page.route("**/api/finance/categories", (route) =>
    route.fulfill({
      json: [
        {
          id: "services",
          name: "Usługi",
          type: "expense",
          is_active: true,
          parent_id: null,
        },
      ],
    }),
  );
  await page.route(
    "**/api/finance/imports/recurring-expense-proposals/evidence/decision",
    async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      const { action, schedule: draft } = route.request().postDataJSON();
      expect(action).toBe("create");
      submissions.push(draft);
      return route.fulfill({ json: { ...draft, id: "schedule" } });
    },
  );
  const offsets: number[] = [];
  await page.route(
    "**/api/finance/imports/recurring-expense-proposals?*",
    (route) => {
      const offset = Number(
        new URL(route.request().url()).searchParams.get("offset"),
      );
      offsets.push(offset);
      return route.fulfill({
        json: submissions.length
          ? { items: [], next_offset: null }
          : offset === 0
            ? { items: [], next_offset: 10 }
            : {
                items: [
                  {
                    account_id: account.id,
                    batch_id: "batch",
                    row_id: "row",
                    transaction_id: transaction.id,
                    import_evidence_id: "evidence",
                    analysis: {
                      status: "proposed",
                      reason: null,
                      proposal: {
                        target: "new_schedule",
                        merchant: "syntetyczny abonament",
                        frequency: "monthly",
                        amount_kind: "stable",
                        amount_minor: -4900,
                        currency: "PLN",
                        formal_deadline: null,
                      },
                      evidence: ["2026-01-05", "2026-02-05", "2026-03-05"].map(
                        (date) => ({
                          source: "bank_import",
                          strong_identity: date,
                          economic_identity: date,
                          occurred_on: date,
                          amount_minor: -4900,
                          currency: "PLN",
                        }),
                      ),
                      existing_conditional_obligations: [],
                      existing_conditional_obligation_snapshot: null,
                    },
                  },
                ],
                next_offset: null,
              },
      });
    },
  );
  await page.goto("/finances");
  await expect(
    page.getByRole("heading", { name: "Propozycje wydatków cyklicznych" }),
  ).toBeVisible();
  expect(offsets).toEqual([]);
  await page.getByRole("button", { name: "Sprawdź propozycje" }).click();
  await expect(
    page.getByText("W tej części historii nie znaleziono propozycji."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Sprawdź kolejne" }).click();
  await expect(
    page.getByRole("link", { name: "Transakcja źródłowa" }),
  ).toHaveAttribute("href", `/finances/transactions?detail=${transaction.id}`);
  await page
    .getByRole("button", { name: /Przejrzyj · syntetyczny abonament/ })
    .click();
  await page
    .getByRole("button", {
      name: "Przygotuj edytowalny formularz harmonogramu",
    })
    .click();
  await expect(page.getByLabel("Nazwa", { exact: true })).toHaveValue(
    "syntetyczny abonament",
  );
  expect(offsets).toEqual([0, 10]);
  expect(submissions).toEqual([]);
  const save = page.getByRole("button", { name: "Dodaj pozycję" });
  await expect(save).toBeDisabled();
  await page.getByLabel("Kategoria", { exact: true }).selectOption("services");
  await page.getByLabel("Dzień (1-28)").fill("12");
  await save.click();
  await expect(
    page.getByText("Brak propozycji w sprawdzonej historii."),
  ).toBeVisible();
  expect(submissions).toEqual([
    expect.objectContaining({
      account_id: account.id,
      category_id: "services",
      due_day: 12,
      fixed_amount_pln: 4900,
      currency: "PLN",
    }),
  ]);
  expect(api.mutations).toEqual([]);
  api.assertClean();
});
