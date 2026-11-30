import type { AccountOverview, AccountView, components } from "@moneymoney/contracts";
import { expect, test, type Page } from "@playwright/test";
import { mockApp, money } from "./fixtures/reports";

const bank: AccountView = {
  id: "01940000-0000-7000-8000-000000000010", name: "Salary account", kind: "bank", currency: "INR",
  isArchived: false, createdAt: "2026-10-01T00:00:00Z", updatedAt: "2026-11-01T00:00:00Z",
  balance: money("INR", -2010, "-₹20.10"), balanceState: "overdraft", balanceAnchor: { asOf: "2026-11-01", amountMinor: -2010 },
};
const card: AccountView = { ...bank, id: "01940000-0000-7000-8000-000000000011", kind: "credit_card", name: "Travel card",
  currency: "USD", balance: null, balanceState: "missing_anchor", balanceAnchor: null };
const old = { ...bank, name: "Old bank", isArchived: true, id: "01940000-0000-7000-8000-000000000012" };
const bill: components["schemas"]["CreditCardBillView"] = {
  id: "01940000-0000-7000-8000-000000000041",
  accountId: card.id,
  statementDate: "2026-11-01",
  dueDate: "2026-11-25",
  periodStart: "2026-10-01",
  periodEnd: "2026-10-31",
  totalDue: { ...money("USD", 12050, "$120.50"), amount: "120.50" },
  minimumDue: { ...money("USD", 1000, "$10.00"), amount: "10.00" },
  paidAmount: money("USD", 750, "$7.50"),
  remainingDue: money("USD", 11300, "$113.00"),
  minimumRemaining: money("USD", 250, "$2.50"),
  status: "overdue",
};

async function setup(page: Page) {
  const accounts = [{ ...bank }, { ...card }];
  const overview = (): AccountOverview => ({
    accounts, positions: accounts.map(account => {
      const zero = money(account.currency, 0, account.currency === "USD" ? "$0.00" : "₹0.00");
      return { currency: account.currency, assets: account.balance ?? zero, liabilities: zero, net: account.balance ?? zero,
        excludedAccounts: account.balance === null ? [account] : [] };
    }),
  });
  await mockApp(page);
  await page.route("**/api/v1/credit-card-bills", route => route.fulfill({ json: [] }));
  await page.route("**/api/v1/accounts?**", route => route.fulfill({ json: [...accounts, old] }));
  await page.route("**/api/v1/accounts/overview", route => route.fulfill({ json: overview() }));
  await page.route("**/api/v1/accounts/*/ledger?**", route => {
    const first = new URL(route.request().url()).searchParams.get("offset") === "0";
    return route.fulfill({ json: { nextOffset: first ? 25 : null, items: [{
      occurredOn: first ? "2026-11-02" : "2026-11-01", sourceKind: first ? "transaction" : "settlement",
      sourceId: first ? "01940000-0000-7000-8000-000000000031" : "01940000-0000-7000-8000-000000000032",
      cashEffect: bank.balance, balanceAfter: bank.balance,
    }] } });
  });
  return accounts;
}

test("groups known balances by currency and opens paginated account history", async ({ page }) => {
  await setup(page);
  await page.goto("/accounts");
  await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Accounts" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("region", { name: "INR" })).toContainText("-₹20.10 Overdraft");
  await expect(page.getByRole("region", { name: "INR" })).toContainText("Known net position");
  await expect(page.getByRole("region", { name: "USD" })).toContainText("Excluded from totals (1): Travel card");
  await page.getByRole("button", { name: "Show archived accounts" }).click();
  await expect(page.getByRole("link", { name: /Old bank/ })).toContainText("Archived");
  await page.getByRole("link", { name: /Salary account/ }).click();
  await expect(page).toHaveURL(new RegExp(`\\?account=${bank.id}$`));
  await page.reload();
  await expect(page.getByRole("link", { name: "View transaction" })).toHaveAttribute("href", /transactions\?entry=.*31$/);
  await page.getByRole("button", { name: "Load older movements" }).click();
  await expect(page.getByText("Settlement", { exact: true })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Accounts", exact: true })).toBeVisible();
});

test("reviews a credit anchor with exact minor units before saving", async ({ page }) => {
  const accounts = await setup(page);
  const writes: unknown[] = [];
  await page.route(`**/api/v1/accounts/${card.id}`, async route => {
    const body = route.request().postDataJSON();
    writes.push(body);
    accounts[1] = { ...card, balanceAnchor: body.balanceAnchor, balanceState: "credit", balance: money("USD", -101, "-$1.01") };
    await route.fulfill({ json: accounts[1] });
  });
  await page.goto(`/accounts?account=${card.id}`);
  await page.getByRole("button", { name: "Set opening balance" }).click();
  const dialog = page.getByRole("dialog");
  await page.getByLabel("Balance type").selectOption("negative");
  const openingDate = page.getByLabel("At start of day");
  await openingDate.fill("2099-01-01");
  await page.getByLabel("Amount (USD)").fill("1.01");
  await page.getByRole("button", { name: "Review opening balance" }).click();
  expect(await openingDate.evaluate((input: HTMLInputElement) => input.validity.rangeOverflow)).toBe(true);
  await expect(dialog).toHaveAccessibleName("Opening balance");
  await openingDate.fill("2026-10-01");
  await page.getByLabel("Amount (USD)").fill("1.001");
  await page.getByRole("button", { name: "Review opening balance" }).click();
  await expect(dialog.getByRole("alert")).toContainText("2 decimal places");
  await page.getByLabel("Amount (USD)").fill("1.01");
  await page.getByRole("button", { name: "Review opening balance" }).click();
  await expect(dialog).toContainText("Credit balance at the start of 2026-10-01");
  expect(writes).toEqual([]);
  await page.getByRole("button", { name: "Confirm and save" }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toEqual([{ expectedUpdatedAt: card.updatedAt, balanceAnchor: { amountMinor: -101, asOf: "2026-10-01" } }]);
  await expect(page.getByRole("main")).toContainText("-$1.01 Credit balance");
  await expect(page.getByText(/^Opening balance .*1\.01$/)).toBeVisible();
});

test("protects an inaccessible deep link and supports narrow dark navigation", async ({ page }) => {
  await setup(page);
  await page.setViewportSize({ width: 375, height: 760 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/accounts?account=someone-elses-account");
  await expect(page.getByRole("main").getByRole("alert")).toHaveText("Account unavailable.");
  await expect(page.getByRole("button", { name: /opening balance/i })).toHaveCount(0);
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Accounts" }).click();
  await expect(page.getByRole("region", { name: "INR" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("keeps a stale correction visible and recoverable", async ({ page }) => {
  await setup(page);
  await page.route(`**/api/v1/accounts/${bank.id}`, route => route.fulfill({ status: 409, json: { error: { code: "account_changed", message: "Account changed" } } }));
  await page.goto(`/accounts?account=${bank.id}`);
  await page.getByRole("button", { name: "Correct opening balance" }).click();
  await page.getByRole("button", { name: "Review opening balance" }).click();
  await page.getByRole("button", { name: "Confirm and save" }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText("This account changed");
});

test("recovers from an overview failure and offers account setup when empty", async ({ page }) => {
  await mockApp(page);
  let fail = true;
  await page.route("**/api/v1/accounts/overview", route => route.fulfill(fail
    ? { status: 400, json: { error: { code: "unavailable", message: "Accounts unavailable" } } }
    : { json: { accounts: [], positions: [] } }));
  await page.goto("/accounts");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Accounts unavailable");
  fail = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("link", { name: "Add an account" })).toHaveAttribute("href", "/settings#accounts");
});

test("opens the transaction identified by a movement", async ({ page }) => {
  await setup(page);
  await page.route("**/api/v1/transactions/*31", route => route.fulfill({ json: {
    id: "01940000-0000-7000-8000-000000000031", type: "expense", amount: "20.10", amountMinor: 2010,
    currency: "INR", amountFormatted: "₹20.10", occurredOn: "2026-11-02", account: bank, toAccount: null,
    category: null, description: "Bus fare", merchant: null, paymentMethod: null, notes: null, version: 1,
    source: "manual", sharedExpenseId: null,
  } }));
  await page.goto(`/accounts?account=${bank.id}`);
  await page.getByRole("link", { name: "View transaction" }).click();
  await expect(page.getByRole("dialog", { name: "Edit transaction" })).toBeVisible();
  await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("20.10");
});

test("shows overdue card bills and exact payment progress on Accounts", async ({ page }) => {
  await setup(page);
  await page.route("**/api/v1/credit-card-bills", route => route.fulfill({
    json: [bill, { ...bill, id: "paid-bill", dueDate: "2026-10-25", status: "paid" }],
  }));
  await page.goto("/accounts");
  const bills = page.getByRole("region", { name: "Credit card bills" });
  await expect(bills.getByText("Overdue", { exact: true })).toBeVisible();
  await expect(bills.getByText("Due 2026-11-25 · USD")).toBeVisible();
  await expect(bills.getByText("$7.50", { exact: true })).toBeVisible();
  await expect(bills.getByText("$113.00", { exact: true })).toBeVisible();
  await expect(bills.getByText("$2.50 left", { exact: true })).toBeVisible();
  await expect(bills.getByRole("listitem")).toHaveCount(1);
  await bills.getByRole("link", { name: "Travel card" }).click();
  await expect(bills.getByRole("listitem")).toHaveCount(2);
  await expect(bills.getByText("Paid", { exact: true })).toBeVisible();
});

test("records, edits, and restores a deleted bill from the card details", async ({ page }) => {
  await setup(page);
  let saved: typeof bill | null = null;
  let removed: typeof bill | null = null;
  let createKey: string | undefined;
  await page.route("**/api/v1/credit-card-bills", route => {
    if (route.request().method() === "GET") return route.fulfill({ json: saved ? [saved] : [] });
    createKey = route.request().headers()["idempotency-key"];
    expect(route.request().postDataJSON()).toEqual({
      accountId: card.id, statementDate: bill.statementDate, dueDate: bill.dueDate,
      periodStart: bill.periodStart, periodEnd: bill.periodEnd, totalDue: "120.50", minimumDue: "10",
    });
    saved = bill;
    return route.fulfill({ status: 201, json: saved });
  });
  await page.route(`**/api/v1/credit-card-bills/${bill.id}`, route => {
    if (route.request().method() === "DELETE") {
      removed = saved;
      saved = null;
      return route.fulfill({ status: 204 });
    }
    expect(route.request().method()).toBe("PUT");
    expect(route.request().postDataJSON()).toMatchObject({ dueDate: "2026-11-29" });
    saved = { ...bill, dueDate: "2026-11-29" };
    return route.fulfill({ json: saved });
  });
  await page.route(`**/api/v1/credit-card-bills/${bill.id}/restore`, route => {
    expect(route.request().method()).toBe("POST");
    saved = removed;
    return route.fulfill({ json: saved });
  });
  await page.goto(`/accounts?account=${card.id}`);
  await page.getByRole("button", { name: "Record bill" }).click();
  const dialog = page.getByRole("dialog", { name: "Record credit card bill" });
  await dialog.getByLabel("Period starts").fill(bill.periodStart);
  await dialog.getByLabel("Period ends").fill(bill.periodEnd);
  await dialog.getByLabel("Statement date").fill(bill.statementDate);
  await dialog.getByLabel("Due date").fill(bill.dueDate);
  await dialog.getByLabel("Total due (USD)").fill("120.50");
  await dialog.getByLabel("Minimum due (USD, optional)").fill("10");
  await dialog.getByRole("button", { name: "Save bill" }).click();
  await expect(dialog).toHaveCount(0);
  expect(createKey).toBeTruthy();

  await page.getByRole("button", { name: "Edit bill for 2026-11-01" }).click();
  const edit = page.getByRole("dialog", { name: "Edit bill" });
  await expect(edit.getByLabel("Total due (USD)")).toHaveValue("120.50");
  await edit.getByLabel("Due date").fill("2026-11-29");
  await edit.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Due 2026-11-29 · USD")).toBeVisible();

  await page.getByRole("button", { name: "Delete bill for 2026-11-01" }).click();
  await page.getByRole("dialog", { name: "Delete bill" }).getByRole("button", { name: "Confirm deletion" }).click();
  await expect(page.getByText("No recorded bills.")).toBeVisible();
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.getByText("Due 2026-11-29 · USD")).toBeVisible();
});
