import { expect, test } from "@playwright/test";
import { mockApp } from "./fixtures/reports";

// Synthetic statements only. The server is stubbed so no transactions can be created.
test.beforeEach(async ({ page }) => {
  await mockApp(page);
  await page.route("**/api/v1/accounts?**", route => route.fulfill({ json: [
    { id: "example", name: "PDF test", currency: "INR", kind: "bank", isArchived: false },
  ] }));
  await page.goto("/transactions");
  await page.getByRole("button", { name: "Import statement" }).click();
  await page.getByRole("dialog").getByLabel("Account", { exact: true }).selectOption("example");
});

for (const [file, expected] of [
  ["centered", [
    '"11/02/25","UPI-ZOMATO DEMO ORDER EXAMPLE LUNCH","DEMO000000000001","320.00",""',
    '"11/02/25","UPI-RAPIDO DEMO RIDE FARE","DEMO000000000002","80.00",""',
    '"14/02/25","SALARY EXAMPLE COMPANY","DEMO000000000003","","2,000.00"',
  ]],
  ["hdfc", ['"10/10/26","UPI-FOOD STORE","012346","350.00",""']],
  ["bank", ['"Salary","X002","","10,000.00"', '"Coffee shop","X003","120.00",""']],
  ["protected", ['"Groceries, market","X001","350.50",""', '"Coffee shop","X003","120.00",""']],
  ["marked", ['"Cafe","","125.60",""', '"Refund","","","88.10"']],
] as const) {
  test(`extracts only reviewed statement columns from ${file}.pdf`, async ({ page }) => {
    let upload = "";
    await page.route("**/api/v1/imports", route => {
      upload = route.request().postData() ?? "";
      return route.fulfill({ status: 422, json: { error: { code: "test", message: "End of fixture" } } });
    });
    await page.getByLabel("Statement file").setInputFiles(`tests/fixtures/statements/${file}.pdf`);
    if (file === "protected") {
      await page.getByLabel("PDF password").fill("wrong");
      await page.getByRole("button", { name: "Read statement" }).click();
      await expect(page.getByText(/correct PDF password/)).toBeVisible();
      expect(upload).toBe("");
      await page.getByLabel("PDF password").fill("demo-123");
    }
    await page.getByRole("button", { name: "Read statement" }).click();
    await expect.poll(() => upload).toContain("Date,Description,Reference,Debit,Credit");
    for (const row of expected) expect(upload).toContain(row);
    expect(upload).not.toMatch(/%PDF|demo-123|Synthetic demo|6,600.00|14,529.50|Closing Balance/);
  });
}

for (const file of ["ambiguous", "blank", "mismatch"]) {
  test(`refuses ${file} PDF before upload`, async ({ page }) => {
    await page.getByLabel("Statement file").setInputFiles(`tests/fixtures/statements/${file}.pdf`);
    await page.getByRole("button", { name: "Read statement" }).click();
    await expect(page.getByRole("alert").filter({ hasText: /clear debit|without readable text|running balances/ })).toBeVisible();
  });
}
