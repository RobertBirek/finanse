import { expect, test } from "@playwright/test";
import { fixtures, transaction } from "./fixtures";

test("projects filter the complete list and request the latest entries of the selected project", async ({
  page,
}) => {
  const api = await fixtures(page);
  const project = {
    id: "00000000-0000-4000-8000-000000000001",
    name: "Remont",
    status: "cancelled",
    deadline: "2026-10-20",
  };
  await page.route("**/api/work/projects", (route) =>
    route.fulfill({
      json: [
        project,
        { ...project, id: "other", name: "Wyjazd", status: "active" },
      ],
    }),
  );
  await page.route("**/api/work/projects/" + project.id, (route) =>
    route.fulfill({ json: project }),
  );
  let status = "todo";
  await page.route("**/api/work/tasks?*", (route) =>
    route.fulfill({
      json: [
        {
          id: "task",
          title: "Wycena",
          status,
          priority: "high",
          due_date: "2026-10-20",
        },
      ],
    }),
  );
  await page.route("**/api/work/tasks/task", (route) => {
    status = route.request().postDataJSON().status;
    return route.fulfill({
      status: status === "cancelled" ? 200 : 422,
      json: { id: "task", status },
    });
  });
  await page.route("**/api/finance/transactions?*", (route) => {
    const params = new URL(route.request().url()).searchParams;
    return route.fulfill({
      json:
        params.get("project_id") === project.id && params.get("limit") === "5"
          ? [
              {
                ...transaction,
                project_id: project.id,
                effective_description: "Farba",
              },
            ]
          : [],
    });
  });
  await page.goto("/projects");
  await expect(page).toHaveTitle("Projekty · Personal Advisor");
  await expect(page.getByText("Wyjazd")).toBeVisible();
  await page.getByRole("button", { name: "Anulowany" }).click();
  await expect(page.getByText("Wyjazd")).toHaveCount(0);
  await page.getByText("Remont").click();
  await expect(page).toHaveTitle("Szczegóły projektu · Personal Advisor");
  await expect(
    page.getByRole("heading", { name: "Remont", level: 1 }),
  ).toBeVisible();
  await expect(page.getByText("Anulowany", { exact: true })).toBeVisible();
  await expect(page.getByText("Farba")).toBeVisible();
  await expect(page.getByText("20.10.2026 — Wydatek")).toBeVisible();
  const select = page.getByRole("combobox", { name: "Status zadania: Wycena" });
  await select.selectOption({ label: "Anulowane" });
  await expect.poll(() => status).toBe("cancelled");
  await expect(select).toHaveValue("cancelled");
  await expect(page.getByRole("alert")).toHaveCount(0);
  api.assertClean();
});

test("empty project filters are reversible and the form preserves a failed draft", async ({
  page,
}) => {
  const api = await fixtures(page);
  await page.route("**/api/work/projects", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status: 503, json: {} })
      : route.fulfill({
          json: [{ id: "p", name: "Bieżący projekt", status: "active" }],
        }),
  );
  await page.goto("/projects");
  await page.getByRole("button", { name: "Wstrzymany" }).click();
  await page.getByRole("button", { name: "Pokaż wszystkie projekty" }).click();
  await expect(page.getByText("Bieżący projekt")).toBeVisible();
  const open = page.getByRole("button", { name: /Nowy projekt/ });
  await open.click();
  const name = page.getByLabel("Nazwa", { exact: true });
  await expect(name).toHaveAttribute("maxlength", "200");
  await name.fill("Nowy szkic");
  await page.getByRole("button", { name: "Utwórz" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  await open.click();
  await expect(name).toHaveValue("Nowy szkic");
  await expect(page.getByRole("alert")).toHaveCount(0);
  api.assertClean();
});
