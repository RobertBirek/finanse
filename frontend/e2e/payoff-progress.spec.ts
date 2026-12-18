import { test, expect } from "@playwright/test";
import { loanFixtures, loanId } from "./loan-fixtures";

test("confirm the monthly total, correct it and archive without changing the ledger", async ({
  page,
}) => {
  const api = await loanFixtures(page);
  await page.addInitScript(
    (theme) => localStorage.setItem("advisor-theme", theme),
    page.viewportSize()!.width < 600 ? "dark" : "light",
  );
  const plan = {
    id: "p",
    version: 1,
    archived: false,
    start_month: "2026-09-01",
    strategy: "snowball",
    planned: 20000,
    credited: 0,
    goals: [
      {
        id: "g",
        name: "Dom",
        loan_id: loanId,
        month: "2026-10-01",
        status: "open",
        changed: false,
        confirmed: 0,
        fee: 250,
        principal: 10000,
      },
      {
        id: "next",
        name: "Auto",
        loan_id: "x",
        month: "2026-11-01",
        status: "future",
        changed: true,
        confirmed: 0,
        fee: 0,
        principal: 10000,
      },
    ],
  };
  await page.route("**/api/finance/loans/strategies/tracking**", (route) => {
    const request = route.request();
    if (request.method() === "GET") return route.fulfill({ json: [plan] });
    if (request.method() === "PUT") {
      expect(request.url()).toContain("/p/targets/g");
      const amount = plan.version === 1 ? 3050 : 12500;
      expect(request.postDataJSON()).toEqual({
        version: plan.version,
        confirmed: amount,
      });
      plan.credited = Math.min(10000, amount);
      plan.goals[0].confirmed = amount;
      plan.goals[0].status = amount === 3050 ? "partial" : "done";
    } else {
      expect(request.url()).toContain("/p/archive");
      expect(request.postDataJSON()).toEqual({ version: 3 });
      plan.archived = true;
    }
    plan.version++;
    return route.fulfill({ status: 204 });
  });
  await page.goto("/finances/loans");
  const toggle = page.getByRole("button", { name: /Postęp planu/ });
  await toggle.press("Enter");
  const region = page.getByRole("region", { name: "Realizacja planu" });
  await expect(region).toContainText("Harmonogram zmieniono");
  await region.getByText("Potwierdź nadpłatę").click();
  const value = region.getByLabel("Łączna nadpłata");
  await value.fill("-1");
  await region.getByText("Potwierdź kwotę").click();
  await expect(region.getByRole("alert")).toBeVisible();
  await value.fill("30,50");
  await region.getByText("Potwierdź kwotę").click();
  await expect(region).toContainText("Częściowo");
  await expect(region).toContainText("30,50 zł z 200,00 zł");
  await region.getByText("Skoryguj kwotę").click();
  await expect(value).toHaveValue("30.50");
  await value.fill("125");
  await region.getByText("Potwierdź kwotę").click();
  await expect(region).toContainText("Ponad cel 25,00");
  await expect(region).toContainText("100,00 zł z 200,00 zł · 50%");
  await page.reload();
  await toggle.click();
  await expect(region).toContainText("Cel osiągnięty");
  await region.getByText("Archiwizuj plan").click();
  expect(plan.archived).toBe(false);
  await region.getByText("Potwierdź archiwizację").click();
  await expect(page.getByText(/Brak aktywnego planu/)).toBeVisible();
  await page.locator("summary").filter({ hasText: "Archiwum ·" }).click();
  await expect(region.getByRole("button")).toHaveCount(0);
  expect(plan.version).toBe(4);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  api.assertLoanClean();
});
