"use client";

import type { components } from "@moneymoney/contracts";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { reportHref } from "@/lib/report-filters";

type Month = components["schemas"]["MonthlyReport"];

export function useMonths() {
  return useQuery({
    queryKey: ["reports", "months"],
    queryFn: ({ signal }) => unwrap<Month[]>(api.GET("/api/v1/reports/months", { signal })),
  });
}

export function MonthlyReports({ rows, selected }: { rows: Month[]; selected?: string }) {
  const [expanded, setExpanded] = useState(false);
  if (!rows.length) return null;
  return (
    <section id="months" aria-label="Monthly reports" className="mt-5 overflow-hidden rounded-[var(--radius-card)] border border-line bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 md:px-5">
        <div>
          <h2 className="font-semibold">Monthly reports</h2>
          <p className="mt-0.5 text-xs text-ink-soft">All recorded months, including imports. Select a month for its category breakdown.</p>
        </div>
        {rows.length > 6 ? <Button size="sm" variant="ghost" onClick={() => setExpanded(!expanded)}>
          {expanded ? "Show recent" : "Show all"}
        </Button> : null}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-y border-line bg-paper text-xs font-medium text-ink-soft">
            <tr><th className="px-4 py-2">Month</th><th className="px-3 text-right">Spent</th>
              <th className="px-3 text-right">Received</th><th className="px-3 text-right">Net</th><th className="px-4 text-right">Transactions</th></tr>
          </thead>
          <tbody className="divide-y divide-line">
            {(expanded ? rows : rows.slice(0, 6)).map(row => {
              const month = row.start.slice(0, 7);
              const key = month + row.currency;
              return <tr key={key} className={selected === key ? "bg-sky-wash" : "hover:bg-paper"}>
                <th scope="row" className="whitespace-nowrap px-4 py-3 font-medium">
                  <Link href={reportHref("month", row.currency, { month })} scroll={false}
                    aria-current={selected === key ? "date" : undefined} className="text-sky-deep underline-offset-4 hover:underline">
                    {row.label} <span className="text-xs text-ink-soft">{row.currency}</span>
                  </Link>
                </th>
                <td className="figure whitespace-nowrap px-3 text-right">{row.expense.formatted}</td>
                <td className="figure whitespace-nowrap px-3 text-right text-income">{row.income.formatted}</td>
                <td className="figure whitespace-nowrap px-3 text-right font-medium">{row.net.formatted}</td>
                <td className="px-4 text-right">
                  <Link className="font-medium whitespace-nowrap text-sky-deep underline underline-offset-4"
                    href={`/transactions?${new URLSearchParams({ from: row.start, to: row.end, currency: row.currency })}`}>
                    View entries
                  </Link>
                </td>
              </tr>;
            })}
          </tbody>
        </table>
      </div>
      <p className="border-t border-line px-4 py-2 text-xs text-ink-soft">Totals exclude transfers. The transaction list includes transfers.</p>
    </section>
  );
}
