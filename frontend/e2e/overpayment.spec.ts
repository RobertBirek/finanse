import { test, expect } from "@playwright/test";
import { loanFixtures } from "./loan-fixtures";

for (const theme of ["light", "dark"]) {
  test("stateless overpayment comparison " + theme, async ({ page }) => {
    const api = await loanFixtures(page);
    let hits = 0;
    await page.route(
      "**/api/finance/loans/overpayment/preview",
      async (route) => {
        hits++;
        expect(route.request().method()).toBe("POST");
        expect(route.request().postDataJSON()).toEqual({
          as_of: "2026-01-01",
          principal: 1000000,
          months: 12,
          rate_bps: 1200,
          extra: 200000,
          fee: 0,
          change_after: null,
          new_rate_bps: null,
        });
        const common = { after_change: null, months: 12, first: 88849 };
        await route.fulfill({
          json: {
            as_of: "2026-01-01",
            baseline: {
              ...common,
              last: 88847,
              interest: 66186,
              total: 1066186,
              savings: 0,
            },
            lower: {
              ...common,
              first: 71079,
              last: 71079,
              interest: 52948,
              total: 1052948,
              savings: 13238,
            },
            shorter: {
              ...common,
              months: 10,
              last: 42990,
              interest: 42631,
              total: 1042631,
              savings: 23555,
            },
          },
        });
      },
    );
    await page.goto("/finances/loans");
    const toggle = page.getByText("Symulator nadpłaty", { exact: true });
    await toggle.focus();
    await page.keyboard.press("Enter");
    await page.evaluate((t) => {
      document.documentElement.dataset.theme = t;
    }, theme);
    const panel = page.locator("details").filter({ has: toggle });
    for (const [name, value] of Object.entries({
      date: "2026-01-01",
      principal: "10000",
      months: "12",
      rate: "12,00",
      extra: "20000",
      fee: "0",
    })) {
      await panel.locator('input[name="' + name + '"]').fill(value);
    }
    const submit = panel.getByText("Porównaj warianty");
    await submit.click();
    await expect(panel.getByRole("alert")).toBeVisible();
    expect(hits).toBe(0);
    await panel.getByLabel("Nadpłata (zł)").fill("2000");
    await submit.click();
    await expect(panel.getByText(/Oszczędność 235,55/)).toBeVisible();
    await expect(panel.getByText(/Oszczędność 132,38/)).toBeVisible();
    expect(
      await panel.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true);
    await panel.getByLabel("Nadpłata (zł)").fill("10");
    await expect(panel.getByText("Krótszy okres")).toHaveCount(0);
    await panel.getByText("Wyczyść").click();
    await expect(panel.getByLabel("Pozostały kapitał (zł)")).toHaveValue("");
    expect(hits).toBe(1);
    expect(api.loanMutations).toEqual([]);
    api.assertLoanClean();
  });
}

test("uses a confirmed bank plan without sending the loan identity", async ({
  page,
}) => {
  const api = await loanFixtures(page, { importedSchedule: true });
  let hits = 0;
  await page.route(
    "**/api/finance/loans/overpayment/preview",
    async (route) => {
      hits++;
      expect(route.request().postDataJSON()).toEqual({
        as_of: "2030-01-31",
        principal: 1000003,
        months: 12,
        rate_bps: 800,
        extra: 50000,
        fee: 0,
        change_after: null,
        new_rate_bps: null,
      });
      await route.fulfill({ status: 422, json: { detail: "synthetic error" } });
    },
  );
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ has: page.getByText("Symulator nadpłaty", { exact: true }) });
  await panel.getByText("Symulator nadpłaty", { exact: true }).click();
  const source = panel.getByRole("combobox", { name: /Źródło danych/ });
  await source.selectOption({ index: 1 });
  const principal = panel.getByLabel("Pozostały kapitał (zł)");
  await expect(principal).toHaveValue("10000,03");
  await expect(principal).not.toBeEditable();
  await expect(panel.getByLabel("Dzień nadpłaty")).toHaveValue("2030-01-31");
  await expect(panel.getByLabel("Pozostałe raty")).toHaveValue("12");
  await panel.getByLabel("Oprocentowanie roczne (%)").fill("8");
  await panel.getByLabel("Nadpłata (zł)").fill("500");
  await panel.getByLabel("Prowizja (zł", { exact: false }).fill("0");
  const compare = panel.getByRole("button", { name: "Porównaj warianty" });
  await compare.click();
  expect(hits).toBe(0);
  const confirm = panel.getByRole("checkbox", {
    name: /Przyjmuję planowany kapitał/,
  });
  await confirm.check();
  await compare.click();
  await expect(panel.getByText(/Nie udało się obliczyć/)).toBeVisible();
  expect(hits).toBe(1);
  await source.selectOption({ index: 2 });
  await expect(confirm).not.toBeChecked();
  await expect(principal).toHaveValue("9100,03");
  await expect(panel.getByLabel("Pozostałe raty")).toHaveValue("11");
  await expect(panel.getByText(/Nie udało się obliczyć/)).toHaveCount(0);
  await panel.getByRole("button", { name: "Wyczyść", exact: true }).click();
  await expect(principal).toHaveValue("");
  await expect(principal).toBeEditable();
  expect(api.loanMutations).toEqual([]);
  api.assertLoanClean();
});

for (const theme of ["light", "dark"]) {
  test(
    "checks liquidity only with an explicit reserve " + theme,
    async ({ page }) => {
      const api = await loanFixtures(page);
      const scenario = {
        months: 1,
        first: 100000,
        after_change: null,
        last: 100000,
        interest: 0,
        total: 100000,
        savings: 0,
      };
      let hits = 0;
      await page.route(
        "**/api/finance/loans/overpayment/liquidity",
        async (route) => {
          const reserve = route.request().postDataJSON().reserve;
          expect(reserve).toBe(hits++ === 0 ? 2000 : 0);
          const reduced = {
            ...scenario,
            first: 96000,
            last: 96000,
            total: 100100,
            savings: -100,
          };
          await route.fulfill({
            json: {
              as_of: "2026-12-29",
              baseline: scenario,
              lower: reduced,
              shorter: reduced,
              liquidity: reserve
                ? {
                    next_payday: "2027-01-01",
                    limit_pln: 2900,
                    minimum_pln: 900,
                    minimum_date: "2026-12-30",
                    before_payday_pln: 6900,
                    reserve_gap_pln: 1100,
                    first_breach: "2026-12-30",
                  }
                : { next_payday: "2027-01-01", reason: "excluded" },
            },
          });
        },
      );
      await page.goto("/finances/loans");
      const toggle = page.getByText("Symulator nadpłaty", { exact: true });
      await toggle.click();
      await page.evaluate((t) => {
        document.documentElement.dataset.theme = t;
      }, theme);
      const panel = page.locator("details").filter({ has: toggle });
      for (const [name, value] of Object.entries({
        date: "2026-12-29",
        principal: "1000",
        months: "1",
        rate: "0",
        extra: "40",
        fee: "1",
        reserve: "-1",
      })) {
        await panel.locator('input[name="' + name + '"]').fill(value);
      }
      const reserve = panel.getByLabel(/Bufor do wypłaty/);
      const submit = panel.getByText("Porównaj warianty");
      await submit.click();
      await expect(panel.getByRole("alert")).toBeVisible();
      expect(hits).toBe(0);
      await reserve.fill("20,00");
      await submit.click();
      const result = panel.getByRole("region", {
        name: "Płynność po nadpłacie",
      });
      await expect(result.getByText("29,00 zł", { exact: true })).toBeVisible();
      await expect(result.getByText("69,00 zł", { exact: true })).toBeVisible();
      await expect(result).toContainText("zabraknie 11,00 zł");
      expect(
        await result.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
      ).toBe(true);
      await reserve.fill("0");
      await expect(result).toHaveCount(0);
      await submit.click();
      await expect(result).toContainText("Nie można wyznaczyć limitu");
      await expect(result.getByText("Limit nadpłaty z buforem")).toHaveCount(0);
      await panel.getByText("Wyczyść").click();
      await expect(result).toHaveCount(0);
      expect(hits).toBe(2);
      expect(api.loanMutations).toEqual([]);
      api.assertLoanClean();
    },
  );
}

test("schedule terms are optional, scoped and invalidated on revision change", async ({
  page,
}) => {
  const fixtures = await loanFixtures(page, { importedSchedule: true });
  let calls = 0;
  await page.route("**/api/finance/loans/*/schedule/*/terms", async (route) => {
    calls++;
    await route.fulfill({
      json:
        calls === 1
          ? {
              status: "current",
              rate_bps: 725,
              fee: null,
              fee_conflict: true,
              effective_date: "2029-12-01",
            }
          : { status: "stale" },
    });
  });
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ has: page.getByText("Symulator nadpłaty", { exact: true }) });
  await panel.locator("summary").click();
  expect(calls).toBe(0);
  const source = panel.getByRole("combobox");
  await source.selectOption({ index: 1 });
  const rate = panel.getByLabel("Oprocentowanie roczne");
  await expect(rate).toHaveValue("7,25");
  await expect(panel.getByLabel("Prowizja")).toHaveValue("");
  await expect(panel.getByRole("status")).toContainText(
    "Prowizja niejednoznaczna",
  );
  await source.selectOption({ index: 2 });
  await expect(panel.getByRole("status")).toContainText("nieaktualne");
  await expect(rate).toHaveValue("");
  await expect(rate).toBeDisabled();
  await source.selectOption({ index: 0 });
  await expect(rate).toBeEnabled();
  await expect(rate).toHaveValue("");
  expect(calls).toBe(2);
  fixtures.assertLoanClean();
});

test("selected agreement replaces both fields, ignores late replies and resets", async ({
  page,
}) => {
  const fixtures = await loanFixtures(page, { importedSchedule: true });
  const files = ["old", "new"].map((id) => ({
    id,
    original_name: id + ".pdf",
    mime_type: "application/pdf",
    created_at: "2026-01-02T00:00:00Z",
    status: "done",
  }));
  await page.route("**/api/documents?**", (route) =>
    route.fulfill({ json: files }),
  );
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/finance/loans/documents/*/terms", async (route) => {
    const old = route.request().url().includes("/old/");
    if (old) await wait;
    await route.fulfill({
      json: {
        status: "current",
        rate_bps: old ? 500 : 725,
        fee: old ? 200 : 0,
      },
    });
  });
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ has: page.getByText("Symulator nadpłaty", { exact: true }) });
  await panel.locator("summary").click();
  const rate = panel.getByLabel("Oprocentowanie roczne");
  await rate.fill("8");
  await panel.getByText("Odczytaj umowę lub aneks").click();
  const select = panel.getByLabel("Umowa lub aneks");
  const started = page.waitForRequest("**/documents/old/terms");
  await select.selectOption("old");
  await started;
  await expect(rate).toBeDisabled();
  await select.selectOption("new");
  await expect(rate).toHaveValue("7,25");
  release();
  await expect(panel.getByLabel("Prowizja")).toHaveValue("0,00");
  await expect(panel.getByLabel(/Potwierdzam, że warunki/)).not.toBeChecked();
  await expect(rate).toHaveValue("7,25");
  await panel.getByRole("button", { name: "Wyczyść", exact: true }).click();
  await expect(rate).toHaveValue("");
  await expect(select).toHaveCount(0);
  fixtures.assertLoanClean();
});
