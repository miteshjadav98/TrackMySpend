"use client";

import type { AccountView, components } from "@moneymoney/contracts";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/field";
import { api, unwrap } from "@/lib/api";
import { accountOverviewKey } from "@/lib/queries";

type Plan = components["schemas"]["DebtPlanView"];
type PlanInput = components["schemas"]["DebtPlanInput"];
type DueAction = components["schemas"]["DebtDueAction"];
type Change = { type: "save"; body: PlanInput } | { type: "move"; body: DueAction } | { type: "delete" };

const cadenceLabels: Record<Plan["cadence"], string> = {
  weekly: "Weekly",
  fortnightly: "Every two weeks",
  monthly: "Monthly",
  quarterly: "Quarterly",
  yearly: "Yearly",
};
const dueLabels: Record<Plan["dueState"], string> = {
  upcoming: "Upcoming", due: "Due today", overdue: "Overdue", paid: "Installment paid",
};

export function DebtPlan({ account }: { account: AccountView }) {
  const [dialog, setDialog] = useState<"edit" | "delete" | DueAction["action"] | null>(null);
  const client = useQueryClient();
  const queryKey = ["accounts", "debt-plan", account.id] as const;
  const params = { path: { account_id: account.id } };
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/debt-plans/{account_id}", { params, signal })),
  });
  const mutation = useMutation({
    mutationFn: async (change: Change) => {
      if (change.type === "delete") {
        await unwrap(api.DELETE("/api/v1/debt-plans/{account_id}", { params }));
      } else if (change.type === "save") {
        return unwrap(api.PUT("/api/v1/debt-plans/{account_id}", { params, body: change.body }));
      } else {
        return unwrap(api.POST("/api/v1/debt-plans/{account_id}/due", { params, body: change.body }));
      }
    },
    onSuccess: async (data) => {
      if (data) client.setQueryData(queryKey, data);
      else await client.invalidateQueries({ queryKey });
      await client.invalidateQueries({ queryKey: accountOverviewKey });
      setDialog(null);
    },
  });
  function open(mode: typeof dialog) {
    if (mutation.isPending) return;
    mutation.reset();
    setDialog(mode);
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? "").trim();
    mutation.mutate({ type: "save", body: {
      lender: value("lender"),
      installment: value("installment") || null,
      cadence: value("cadence") as PlanInput["cadence"],
      nextDueDate: value("nextDueDate"),
      note: value("note") || null,
    } });
  }
  const plan = query.data?.plan;
  const repayments = query.data?.recentRepayments ?? [];
  const title = dialog === "delete" ? "Delete debt plan"
    : dialog === "advance" ? "Advance due date"
    : dialog === "skip" ? "Skip installment"
    : plan ? "Edit debt plan" : "Add debt plan";

  return <section aria-labelledby="debt-plan-title" className="space-y-4 rounded-[var(--radius-card)] border border-line bg-surface p-5 shadow-[var(--shadow-card)]">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <h2 id="debt-plan-title" className="display text-xl font-semibold">Debt plan</h2>
      {query.isSuccess && <Button onClick={() => open("edit")}>{plan ? "Edit plan" : "Add debt plan"}</Button>}
    </header>
    {query.isPending && <p role="status">Loading debt plan…</p>}
    {query.isError && <div className="space-y-2">
      <p role="alert">{query.error.message}</p><Button onClick={() => query.refetch()}>Retry loading debt plan</Button>
    </div>}
    {query.isSuccess && <>
      {plan ? <>
        <div className="flex flex-wrap justify-between gap-2">
          <div><p className="break-words font-semibold">{plan.lender}</p><p className="text-sm text-ink-soft">{cadenceLabels[plan.cadence]}</p></div>
          <p className={plan.dueState === "overdue" ? "font-medium text-danger" : "font-medium"}>{dueLabels[plan.dueState]}</p>
        </div>
        <dl className="grid grid-cols-2 gap-3 rounded-lg bg-paper p-3 text-sm sm:grid-cols-3">
          <div><dt className="text-ink-soft">Next due</dt><dd className="figure">{plan.nextDueDate}</dd></div>
          <div><dt className="text-ink-soft">Installment</dt><dd className="figure">{plan.installment?.formatted ?? "Unspecified"}</dd></div>
          <div><dt className="text-ink-soft">Repaid this cycle</dt><dd className="figure">{plan.paidThisCycle.formatted}</dd></div>
        </dl>
        {plan.note && <p className="whitespace-pre-wrap break-words text-sm text-ink-soft">{plan.note}</p>}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => open("advance")}>Advance due date</Button>
          <Button size="sm" onClick={() => open("skip")}>Skip installment</Button>
          <Button size="sm" variant="ghost" onClick={() => open("delete")}>Delete plan</Button>
        </div>
      </> : <p className="text-ink-soft">No debt plan for this loan.</p>}
      <div>
        <h3 className="font-semibold">Recent repayments</h3>
        {repayments.length ? <ul className="divide-y divide-line">{repayments.map(row => (
          <li key={row.transactionId} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <Link className="font-medium text-sky-deep underline underline-offset-4" href={`/transactions?entry=${row.transactionId}`}>
              Repayment on {row.occurredOn}
            </Link>
            <span className="figure">{row.amount.formatted}</span>
          </li>
        ))}</ul> : <p className="text-sm text-ink-soft">No repayments recorded.</p>}
      </div>
    </>}
    {dialog && <Dialog open title={title} description={account.name} onClose={() => open(null)}>
      {dialog === "edit" ? <form onSubmit={submit}>
        <fieldset disabled={mutation.isPending} className="grid gap-4 sm:grid-cols-2">
          <label>Lender<Input name="lender" required maxLength={120} defaultValue={plan?.lender} /></label>
          <label>Installment ({account.currency}, optional)<Input name="installment" inputMode="decimal" maxLength={24} defaultValue={plan?.installment?.amount} /></label>
          <label>Cadence<select name="cadence" className="mt-1 block w-full rounded-md border border-line bg-surface p-2" defaultValue={plan?.cadence ?? "monthly"}>
            {Object.entries(cadenceLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
          <label>Next due date<Input type="date" name="nextDueDate" required defaultValue={plan?.nextDueDate} /></label>
          <label className="sm:col-span-2">Note (optional)<Input name="note" maxLength={500} defaultValue={plan?.note ?? ""} /></label>
          <Button type="submit" variant="primary" className="justify-self-start" busy={mutation.isPending}>Save plan</Button>
        </fieldset>
      </form> : plan && <div className="grid gap-4">
        <p>{dialog === "delete" ? "Delete this reminder? Your balance and repayments will stay in the ledger."
          : `Move the due date from ${plan.nextDueDate} to the next scheduled date?`}</p>
        <div className="flex flex-wrap gap-2">
          <Button disabled={mutation.isPending} onClick={() => open(null)}>Cancel</Button>
          <Button variant={dialog === "delete" ? "danger" : "primary"} busy={mutation.isPending}
            onClick={() => mutation.mutate(dialog === "delete" ? { type: "delete" } : {
              type: "move", body: { action: dialog, expectedNextDueDate: plan.nextDueDate },
            })}>Confirm {dialog === "delete" ? "deletion" : dialog === "skip" ? "skip" : "advance"}</Button>
        </div>
      </div>}
      {mutation.error && <p role="alert" className="mt-3 text-danger">{mutation.error.message}</p>}
    </Dialog>}
  </section>;
}
