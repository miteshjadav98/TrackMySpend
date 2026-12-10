import { expect, test } from "@playwright/test";
import type { MeView } from "@moneymoney/contracts";
import { mockApp } from "./fixtures/reports";

test("saves assistant language independently from number formatting", async ({ page }) => {
  await mockApp(page);
  const me: MeView = {
    user: {
      id: "01940000-0000-7000-8000-000000000001",
      email: "language@example.test",
      displayName: "Language tester",
      createdAt: "2026-11-01T00:00:00Z",
    },
    profile: {
      baseCurrency: "INR",
      timezone: "Asia/Kolkata",
      locale: "en-IN",
      assistantLanguage: "english",
    },
  };
  await page.route("**/api/v1/me", route => route.fulfill({ json: me }));
  await page.route("**/api/v1/auth/sessions", route => route.fulfill({ json: [] }));
  await page.route("**/api/v1/merchant-rules**", route =>
    route.fulfill({ json: { items: [], nextCursor: null } }));
  await page.route("**/api/v1/me/profile", route => {
    expect(route.request().postDataJSON()).toMatchObject({
      assistantLanguage: "gujarati", locale: "en-IN",
    });
    me.profile.assistantLanguage = "gujarati";
    return route.fulfill({ json: me });
  });
  await page.goto("/settings");
  await page.getByLabel("Assistant language").selectOption("gujarati");
  await expect(page.getByLabel("Number format")).toHaveValue("en-IN");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Settings saved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Assistant language")).toHaveValue("gujarati");
  await expect(page.getByLabel("Number format")).toHaveValue("en-IN");
});
