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
