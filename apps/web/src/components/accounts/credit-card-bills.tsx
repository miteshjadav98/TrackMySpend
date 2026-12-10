"use client";

import type { AccountView, components } from "@moneymoney/contracts";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { CreditCardBillEditor } from "@/components/accounts/credit-card-bill-editor";
import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { creditCardBillsKey } from "@/lib/queries";

export type CreditCardBill = components["schemas"]["CreditCardBillView"];

const statusLabels: Record<CreditCardBill["status"], string> = {
  open: "Upcoming",
  partially_paid: "Partially paid",
  paid: "Paid",
  overdue: "Overdue",
};

export function CreditCardBills({
  accounts,
  manage = false,
  upcomingBills,
}: {
  accounts: AccountView[];
  manage?: boolean;
  upcomingBills?: CreditCardBill[];
}) {
  const [editor, setEditor] = useState<{ bill?: CreditCardBill; removing?: boolean } | null>(null);
  const query = useQuery({
    queryKey: creditCardBillsKey,
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/credit-card-bills", { signal })),
    enabled: manage,
  });
  const accountsById = new Map(accounts.map((account) => [account.id, account]));
  const managedAccount = manage ? accounts[0] : undefined;
  const bills = upcomingBills ?? (query.data ?? []).filter(bill => accountsById.has(bill.accountId));

  return (
    <section className="rounded-[var(--radius-card)] border border-line bg-surface p-5 shadow-[var(--shadow-card)]" aria-labelledby="credit-card-bills-heading">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="credit-card-bills-heading" className="display text-xl font-semibold">Credit card bills</h2>
        {managedAccount && <Button onClick={() => setEditor({})}>Record bill</Button>}
      </header>
      {manage && query.isPending && <p role="status" className="mt-3">Loading bills…</p>}
      {manage && query.isError && <div className="mt-3 flex flex-wrap items-center gap-2">
        <p role="alert">{query.error.message}</p>
        <Button size="sm" onClick={() => query.refetch()}>Retry loading bills</Button>
      </div>}
      {(!manage || query.isSuccess) && bills.length === 0 && (
        <p className="mt-3 text-ink-soft">{manage ? "No recorded bills." : "No upcoming or overdue bills."}</p>
      )}
      <ul className="divide-y divide-line">
        {bills.map((bill) => (
          <li key={bill.id} className="space-y-3 py-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                {manage ? <p className="font-semibold">Statement {bill.statementDate}</p> : (
                  <Link className="font-semibold text-sky-deep underline underline-offset-4" href={`/accounts?account=${bill.accountId}`}>
                    {accountsById.get(bill.accountId)?.name}
                  </Link>
                )}
                <p className="text-sm text-ink-soft">Due {bill.dueDate} · {bill.totalDue.currency}</p>
                {manage && <p className="text-sm text-ink-soft">Period {bill.periodStart} to {bill.periodEnd}</p>}
              </div>
              <p className={bill.status === "overdue" ? "font-medium text-danger" : "font-medium"}>
                {statusLabels[bill.status]}
              </p>
            </div>
            <dl className="grid grid-cols-2 gap-3 rounded-lg bg-paper p-3 text-sm sm:grid-cols-4">
              <div><dt className="text-ink-soft">Total due</dt><dd className="figure font-medium">{bill.totalDue.formatted}</dd></div>
              <div><dt className="text-ink-soft">Paid so far</dt><dd className="figure font-medium">{bill.paidAmount.formatted}</dd></div>
              <div><dt className="text-ink-soft">Remaining</dt><dd className="figure font-medium">{bill.remainingDue.formatted}</dd></div>
              {bill.minimumRemaining && (
                <div><dt className="text-ink-soft">Minimum due</dt><dd className="figure font-medium">
                  {bill.minimumRemaining.amountMinor > 0 ? `${bill.minimumRemaining.formatted} left` : "Met"}
                </dd></div>
              )}
            </dl>
            {manage && <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={() => setEditor({ bill })} aria-label={`Edit bill for ${bill.statementDate}`}>Edit bill</Button>
              <Button size="sm" variant="ghost" onClick={() => setEditor({ bill, removing: true })} aria-label={`Delete bill for ${bill.statementDate}`}>Delete bill</Button>
            </div>}
          </li>
        ))}
      </ul>
      {editor && managedAccount && <CreditCardBillEditor account={managedAccount} {...editor} close={() => setEditor(null)} />}
    </section>
  );
}
