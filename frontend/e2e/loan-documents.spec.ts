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
