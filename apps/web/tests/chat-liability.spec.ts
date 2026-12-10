/** Saved liability cards use exact server values and link to the owning account. */
import type { ConversationDetail, LiabilityInteraction } from "@moneymoney/contracts";
import { expect, test, type Page } from "@playwright/test";

import { mockApp, money, overview } from "./fixtures/reports";

const ID = "01940000-0000-7000-8000-000000000010";
const BANK = "01940000-0000-7000-8000-000000000011";
const LOAN = "01940000-0000-7000-8000-000000000012";

async function chat(page: Page, card: LiabilityInteraction) {
  const data = overview();
  const detail: ConversationDetail = {
    conversation: { id: ID, title: "Accounts", status: "active", createdAt: data.generatedAt, lastMessageAt: data.generatedAt },
    messages: [{
      id: ID, role: "assistant", content: "Here is your account information.", ui: [card],
      status: "completed", replyToId: null, clientMessageId: null, createdAt: data.generatedAt,
    }],
    hasMoreMessages: false, pendingInteraction: null, suggestions: [],
  };
  await mockApp(page);
  await page.route(`**/api/v1/conversations/${ID}`, route => route.fulfill({ json: detail }));
  await page.route("**/api/v1/reports/summary**", route => route.fulfill({ json: {
    period: data.period, baseCurrency: "INR", currencies: [], transactionCount: 0,
    generatedAt: data.generatedAt, dataSource: data.dataSource,
  } }));
  await page.goto(`/chat/${ID}`);
}

test("saved position keeps exact values and unknown currencies visible", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 760 });
  await chat(page, {
    type: "liability", id: "position-fixture", version: 1, kind: "account_position",
    language: "english", hasMore: false, accountHref: "/accounts", accounts: [], obligations: [],
    positions: [
      {
        currency: "INR", assets: money("INR", 12481, "₹124.81"), liabilities: money("INR", 0, "₹0.00"),
        net: money("INR", 12481, "₹124.81"), excludedAccounts: [],
      },
      {
        currency: "USD", assets: null, liabilities: null, net: null,
        excludedAccounts: [{ id: BANK, name: "Travel bank", kind: "bank" }],
      },
    ],
  });
  const card = page.getByRole("region", { name: "Position by currency" });
  await expect(card).toContainText("₹124.81");
  await expect(card).not.toContainText("$0.00");
  await expect(card.getByText("Unknown balances excluded")).toBeVisible();
  await expect(card.getByRole("link", { name: "Travel bank" })).toHaveAttribute("href", `/accounts?account=${BANK}`);
  await expect(card.getByRole("link", { name: "Open Accounts" })).toHaveAttribute("href", "/accounts");
  expect(await card.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
  await page.reload();
  await expect(card.getByRole("heading", { name: "USD" })).toBeVisible();
});

test("Gujarati loan card labels the scheduled amount and recorded payments", async ({ page }) => {
  await chat(page, {
    type: "liability", id: "next-due-fixture", version: 1, kind: "next_due",
    language: "gujarati", hasMore: false, accountHref: `/accounts?account=${LOAN}`, accounts: [], positions: [],
    obligations: [{
      id: LOAN, account: { id: LOAN, name: "Home loan", kind: "loan" },
      dueOn: "2026-11-15", amount: money("INR", 20025, "₹200.25"), paid: money("INR", 3500, "₹35.00"), status: "overdue",
    }],
  });
  const card = page.getByRole("region", { name: "આગામી ચુકવણીઓ" });
  await expect(card).toContainText("મુદત વીતી");
  await expect(card).toContainText("નક્કી કરેલો હપ્તો");
  await expect(card).toContainText("₹200.25");
  await expect(card).toContainText("₹35.00");
  await expect(card.getByRole("link", { name: "Home loan" })).toHaveAttribute("href", `/accounts?account=${LOAN}`);
  await expect(card.locator("time")).toHaveAttribute("datetime", "2026-11-15");
});
