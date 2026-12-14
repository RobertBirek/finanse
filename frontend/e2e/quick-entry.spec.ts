import { test, expect } from "@playwright/test";
import { fixtures } from "./fixtures";

for (const [view, endpoint, input, button, field] of [
  ["/inbox", "/api/inbox/items", "#inbox-content", "Zapisz", "content"],
  ["/today", "/api/work/tasks", "#quick-task-title", "Dodaj", "title"],
]) {
  test(`${view} preserves a new draft while saving the previous entry`, async ({
    page,
  }) => {
    const api = await fixtures(page);
    let release!: () => void;
    const pending = new Promise<void>((resolve) => {
      release = resolve;
    });
    const writes: string[] = [];
    await page.route(
      (url) => url.pathname === endpoint,
      async (route) => {
        const req = route.request();
        if (req.method() === "GET") return route.fulfill({ json: [] });
        if (req.method() !== "POST") return route.fallback();
        writes.push(req.postDataJSON()[field]);
        await pending;
        await route.fulfill({
          status: 201,
          json: { id: "saved", [field]: writes[0] },
        });
      },
    );
    await page.goto(view);
    const editor = page.locator(input);
    await editor.fill("Pierwszy wpis");
    await editor.press("Enter");
    try {
      await expect.poll(() => writes.length).toBe(1);
      await editor.fill("Kolejny szkic");
      await editor.press("Enter");
    } finally {
      release();
    }
    await expect(
      page.getByRole("button", { name: button, exact: true }),
    ).toBeEnabled();
    await expect(editor).toHaveValue("Kolejny szkic");
    expect(writes).toEqual(["Pierwszy wpis"]);
    api.assertClean();
  });
}
