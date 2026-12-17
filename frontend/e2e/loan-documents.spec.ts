import { test, expect } from "@playwright/test";
import { loanFixtures, loanId } from "./loan-fixtures";

test("propose, confirm, reuse and detach an annex without modifying its original", async ({
  page,
}) => {
  const fixtures = await loanFixtures(page, { importedSchedule: true });
  const file = {
    id: "annex",
    original_name: "aneks.pdf",
    mime_type: "application/pdf",
    created_at: "2026-01-02T00:00:00Z",
    status: "done",
  };
  let added = false,
    writes = 0;
  const base = "**/api/finance/loans/documents/";
  await page.route("**/api/documents?**", (route) =>
    route.fulfill({ json: [file] }),
  );
  await page.route(base + "links", (route) =>
    route.fulfill({
      json: added
        ? [
            {
              id: "saved",
              document_id: file.id,
              name: file.original_name,
              ordinal: 3,
              loan_id: loanId,
              available: true,
            },
          ]
        : [],
    }),
  );
  await page.route(base + "annex/match", (route) =>
    route.fulfill({
      json: {
        suggested_id: loanId,
        ordinal: 3,
        reason: "schedule",
        fingerprint: "a".repeat(64),
      },
    }),
  );
  await page.route(base + "annex/link", (route) => {
    expect(route.request().method()).toBe("PUT");
    expect(route.request().postDataJSON()).toEqual({
      loan_id: loanId,
      confirmed: true,
      fingerprint: "a".repeat(64),
    });
    added = true;
    writes++;
    return route.fulfill({ status: 204 });
  });
  await page.route(base + "links/saved", (route) => {
    expect(route.request().method()).toBe("DELETE");
    added = false;
    writes++;
    return route.fulfill({ status: 204 });
  });
  await page.goto("/finances/loans");
  const panel = page
    .locator("details")
    .filter({ has: page.getByText("Umowy i aneksy", { exact: true }) });
  await panel.locator("summary").click();
  await panel.getByLabel("Dokument do przypisania").selectOption("annex");
  await expect(panel.getByLabel("Kredyt do powiązania")).toHaveValue(loanId);
  await expect(panel.getByRole("status")).toContainText("Aneks nr 3");
  expect(writes).toBe(0);
  await panel.getByText("Zatwierdź przypisanie").click();
  await expect(panel.getByText(/Luka w numeracji/)).toBeVisible();
  await page.reload();
  const simulator = page
    .locator("details")
    .filter({ has: page.getByText("Symulator nadpłaty", { exact: true }) });
  await simulator.locator("summary").click();
  await simulator.getByText("Odczytaj umowę lub aneks").click();
  await expect(simulator.locator("optgroup option")).toHaveText(
    "Aneks nr 3 · aneks.pdf",
  );
  await panel.locator("summary").click();
  await panel.getByText("Odłącz", { exact: true }).click();
  expect(writes).toBe(1);
  await panel.getByText("Potwierdź odłączenie").click();
  await expect(panel.getByText(/Luka w numeracji/)).toHaveCount(0);
  expect(writes).toBe(2);
  fixtures.assertLoanClean();
});

for (const strategy of [false, true]) {
  test(
    "compare linked PDFs with explicit sources in " +
      (strategy ? "strategy" : "overpayment"),
    async ({ page }) => {
      const fixtures = await loanFixtures(page, { importedSchedule: true });
      const files = ["a", "b"].map((id, ordinal) => ({
        id,
        ordinal,
        document_id: id,
        name: id + ".pdf",
        loan_id: loanId,
        available: true,
      }));
      await page.route("**/api/documents?**", (route) =>
        route.fulfill({ json: [] }),
      );
      await page.route("**/api/finance/loans/documents/links", (route) =>
        route.fulfill({ json: files }),
      );
      let reads = 0;
      await page.route(
        "**/api/finance/loans/*/document-comparison?**",
        (route) => {
          expect(route.request().method()).toBe("GET");
          expect(route.request().url()).toContain(
            loanId + "/document-comparison?first=a&second=b",
          );
          reads++;
          return route.fulfill({
            json: files.map((f, i) => ({
              link_id: f.id,
              status: "current",
              rate_bps: i ? 600 : 725,
              fee: i ? null : 0,
              fee_conflict: !!i,
              original_amount: i ? null : 2000000,
              effective_date: "2026-03-01",
            })),
          });
        },
      );
      await page.goto("/finances/loans");
      const panel = page
        .locator("details")
        .filter({
          hasText: strategy
            ? "Porównaj strategie spłaty"
            : "Symulator nadpłaty",
        })
        .first();
      await panel.locator("summary").first().click();
      const row = strategy
        ? panel.getByRole("group", { name: "Kredyt 1" })
        : panel;
      if (strategy) {
        await panel.getByLabel("Miesiąc ostatniej").fill("2030-01");
        await row.getByRole("combobox").selectOption({ index: 1 });
      }
      await row.getByText("Odczytaj umowę lub aneks").click();
      await row.getByLabel("Porównaj przypisane dokumenty").check();
      const compare = row.getByRole("region", {
        name: "Porównanie dokumentów",
      });
      await compare.getByLabel("Dokument A").selectOption("a");
      expect(reads).toBe(0);
      await compare.getByLabel("Dokument B").selectOption("b");
      await expect(compare.getByText("Różne wartości")).toBeVisible();
      await expect(compare.getByText("Niejednoznaczne")).toBeVisible();
      await compare.getByLabel("Źródło · Stopa").selectOption("b");
      const fees = compare.getByLabel("Źródło · Prowizja");
      await expect(fees.locator('option[value="b"]')).toHaveCount(0);
      await fees.selectOption("a");
      const rate = compare.locator('input[name^="rate"]');
      await expect(rate).toHaveCount(0);
      await compare.getByLabel("Potwierdzam aktualność").check();
      await expect(rate).toHaveValue("6,00");
      await expect(compare.locator('input[name^="fee"]')).toHaveValue("0,00");
      if (strategy)
        await expect(row.getByLabel("Kapitał po racie")).toHaveValue(
          "10000.03",
        );
      await fees.selectOption("manual");
      await expect(rate).toHaveCount(0);
      await expect(
        compare.getByLabel("Potwierdzam aktualność"),
      ).not.toBeChecked();
      expect(reads).toBe(1);
      fixtures.assertLoanClean();
    },
  );
}
