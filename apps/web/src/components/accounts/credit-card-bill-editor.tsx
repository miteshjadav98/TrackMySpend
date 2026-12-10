"use client";

import type { AccountView, components } from "@moneymoney/contracts";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { api, newKey, unwrap } from "@/lib/api";
import { accountOverviewKey, creditCardBillsKey } from "@/lib/queries";

export function CreditCardBillEditor({
  account,
  bill,
  removing,
  close,
}: {
  account: AccountView;
  bill?: components["schemas"]["CreditCardBillView"];
  removing?: boolean;
  close: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lastCreate = useRef<{ body: string; key: string } | null>(null);
  const client = useQueryClient();
  const toast = useToast();

  async function write(action: () => Promise<unknown>, successMessage: string, undo?: () => void) {
    setBusy(true);
    setError("");
    try {
      await action();
      await Promise.all([
        client.invalidateQueries({ queryKey: creditCardBillsKey }),
        client.invalidateQueries({ queryKey: accountOverviewKey }),
      ]);
      toast(successMessage, undo ? { action: { label: "Undo", onClick: undo } } : undefined);
      close();
    } catch (caught) {
      setError((caught as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? "").trim();
    const body = {
      periodStart: value("periodStart"),
      periodEnd: value("periodEnd"),
      statementDate: value("statementDate"),
      dueDate: value("dueDate"),
      totalDue: value("totalDue"),
      minimumDue: value("minimumDue") || null,
    };
    if (bill) {
      void write(() => unwrap(api.PUT("/api/v1/credit-card-bills/{bill_id}", {
        params: { path: { bill_id: bill.id } },
        body,
      })), "Bill updated");
      return;
    }
    const serialized = JSON.stringify(body);
    if (lastCreate.current?.body !== serialized) lastCreate.current = { body: serialized, key: newKey() };
    const key = lastCreate.current.key;
    void write(() => unwrap(api.POST("/api/v1/credit-card-bills", {
      headers: { "Idempotency-Key": key },
      body: { ...body, accountId: account.id },
    })), "Bill recorded");
  }

  function remove() {
    if (!bill) return;
    const params = { path: { bill_id: bill.id } };
    void write(() => unwrap(api.DELETE("/api/v1/credit-card-bills/{bill_id}", {
      params,
    })), "Bill deleted", async () => {
      try {
        await unwrap(api.POST("/api/v1/credit-card-bills/{bill_id}/restore", { params }));
        await Promise.all([
          client.invalidateQueries({ queryKey: creditCardBillsKey }),
          client.invalidateQueries({ queryKey: accountOverviewKey }),
        ]);
        toast("Bill restored");
      } catch (caught) {
        toast((caught as Error).message, { tone: "error" });
      }
    });
  }

  const title = removing ? "Delete bill" : bill ? "Edit bill" : "Record credit card bill";
  return (
    <Dialog open title={title} description={account.name} onClose={() => { if (!busy) close(); }}>
      {removing && bill ? (
        <div className="grid gap-4">
          <p>Delete the statement dated {bill.statementDate}? Its payment transfers will remain in your transaction history.</p>
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy} onClick={close}>Cancel</Button>
            <Button variant="danger" busy={busy} onClick={remove}>Confirm deletion</Button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit}>
          <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2">
            <label>Period starts<Input type="date" name="periodStart" required defaultValue={bill?.periodStart} /></label>
            <label>Period ends<Input type="date" name="periodEnd" required defaultValue={bill?.periodEnd} /></label>
            <label>Statement date<Input type="date" name="statementDate" required defaultValue={bill?.statementDate} /></label>
            <label>Due date<Input type="date" name="dueDate" required defaultValue={bill?.dueDate} /></label>
            <label>Total due ({account.currency})<Input name="totalDue" required inputMode="decimal" maxLength={24} defaultValue={bill?.totalDue.amount} /></label>
            <label>Minimum due ({account.currency}, optional)<Input name="minimumDue" inputMode="decimal" maxLength={24} defaultValue={bill?.minimumDue?.amount} /></label>
            <Button className="justify-self-start" variant="primary" type="submit" busy={busy}>{bill ? "Save changes" : "Save bill"}</Button>
          </fieldset>
        </form>
      )}
      {error && <p role="alert" className="mt-3 text-danger">{error}</p>}
    </Dialog>
  );
}
