"use client";

import type { LiabilityInteraction } from "@moneymoney/contracts";
import Link from "next/link";

import { useMe } from "@/lib/queries";

const copy = {
  english: {
    account_balance: "Account balances",
    account_position: "Position by currency",
    next_due: "Next payments",
    bill_saved: "Card bill saved",
    plan_saved: "Loan plan saved",
    openAccounts: "Open Accounts",
    more: "Open Accounts to see more.",
    held: "Held",
    owed: "Owed",
    overdraft: "Overdraft",
    credit: "Credit balance",
    missing_anchor: "Unknown balance · opening balance missing",
    currency_mismatch: "Unknown balance · currency mismatch",
    assets: "Known assets",
    liabilities: "Known liabilities",
    net: "Known net position",
    excluded: "Unknown balances excluded",
    overdue: "Overdue",
    open: "Open",
    partially_paid: "Partially paid",
    paid: "Paid",
    due: "Due",
    upcoming: "Upcoming",
    paidAmount: "Recorded payments",
    remaining: "Remaining due",
    installment: "Scheduled installment",
    notSet: "Amount not set",
  },
  hinglish: {
    account_balance: "Account balances",
    account_position: "Har currency mein position",
    next_due: "Agle payments",
    bill_saved: "Card bill save ho gaya",
    plan_saved: "Loan plan save ho gaya",
    openAccounts: "Accounts kholein",
    more: "Aur dekhne ke liye Accounts kholein.",
    held: "Jama balance",
    owed: "Dena hai",
    overdraft: "Overdraft",
    credit: "Credit balance",
    missing_anchor: "Balance maloom nahi · opening balance set nahi hai",
    currency_mismatch: "Balance maloom nahi · currency alag hai",
    assets: "Maloom assets",
    liabilities: "Maloom liabilities",
    net: "Maloom net position",
    excluded: "In accounts ka balance maloom nahi",
    overdue: "Overdue",
    open: "Baaki",
    partially_paid: "Kuch payment hui hai",
    paid: "Chuka diya",
    due: "Dena hai",
    upcoming: "Aane wala",
    paidAmount: "Record kiye gaye payments",
    remaining: "Baaki payment",
    installment: "Tai ki gayi kisht",
    notSet: "Amount set nahi hai",
  },
  gujarati: {
    account_balance: "ખાતાંનાં બેલેન્સ",
    account_position: "ચલણ પ્રમાણે નાણાકીય સ્થિતિ",
    next_due: "આગામી ચુકવણીઓ",
    bill_saved: "કાર્ડનું બિલ સાચવ્યું",
    plan_saved: "લોનની યોજના સાચવી",
    openAccounts: "ખાતાં ખોલો",
    more: "વધુ જોવા ખાતાં ખોલો.",
    held: "ખાતામાં જમા",
    owed: "ચૂકવવાનું બાકી",
    overdraft: "ઓવરડ્રાફ્ટ",
    credit: "ક્રેડિટ બેલેન્સ",
    missing_anchor: "બેલેન્સ અજાણ · શરૂઆતનું બેલેન્સ આપેલું નથી",
    currency_mismatch: "બેલેન્સ અજાણ · ચલણ મેળ ખાતું નથી",
    assets: "જાણીતી સંપત્તિ",
    liabilities: "જાણીતી જવાબદારી",
    net: "જાણીતી ચોખ્ખી સ્થિતિ",
    excluded: "અજાણ બેલેન્સવાળાં ખાતાં ગણતરીની બહાર",
    overdue: "મુદત વીતી",
    open: "બાકી",
    partially_paid: "આંશિક ચુકવણી",
    paid: "ચૂકવ્યું",
    due: "ચૂકવવાનું છે",
    upcoming: "આગામી",
    paidAmount: "નોંધાયેલી ચુકવણીઓ",
    remaining: "બાકી રકમ",
    installment: "નક્કી કરેલો હપ્તો",
    notSet: "રકમ નક્કી નથી",
  },
};

const accountLink = "min-w-0 break-words font-semibold text-sky-deep underline underline-offset-4";
const accountHref = (id: string) => `/accounts?account=${id}`;
const languageTag = { english: "en-IN", hinglish: "hi-Latn", gujarati: "gu-IN" };

/** Draw fixed balance and due snapshots with pre-formatted amounts from the server. */
export function LiabilityCard({ interaction }: { interaction: LiabilityInteraction }) {
  const locale = useMe().data?.profile.locale ?? "en-IN";
  if (interaction.version !== 1) return null;
  const label = copy[interaction.language];
  const title = label[interaction.kind];
  const dates = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: "UTC" });
  return (
    <section
      aria-label={title}
      lang={languageTag[interaction.language]}
      className="mt-2 min-w-0 rounded-[var(--radius-card)] border border-line bg-surface shadow-[var(--shadow-card)]"
    >
      <h3 className="display border-b border-line px-4 py-3 text-base font-semibold">{title}</h3>
      {interaction.accounts.length ? (
        <ul className="divide-y divide-line px-4">
          {interaction.accounts.map(account => (
            <li key={account.id} className="flex flex-wrap items-baseline justify-between gap-2 py-3 text-sm">
              <Link href={accountHref(account.id)} className={accountLink}>{account.name}</Link>
              <span className="flex flex-wrap gap-x-2">
                <span className="text-ink-soft">{label[account.balanceState]}</span>
                {account.balance ? <strong className="figure">{account.balance.formatted}</strong> : null}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      {interaction.positions.length ? (
        <div className="divide-y divide-line px-4">
          {interaction.positions.map(position => (
            <div key={position.currency} className="space-y-2 py-3">
              <h4 className="font-semibold">{position.currency}</h4>
              {position.net ? (
                <dl className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {([
                    [label.assets, position.assets], [label.liabilities, position.liabilities], [label.net, position.net],
                  ] as const).map(([name, amount]) => (
                    <div key={name} className="min-w-0 rounded-lg bg-paper px-3 py-2">
                      <dt className="text-xs text-ink-soft">{name}</dt>
                      <dd className="figure break-words font-semibold">{amount?.formatted}</dd>
                    </div>
                  ))}
                </dl>
              ) : null}
              {position.excludedAccounts.length ? (
                <div className="text-sm text-ink-soft">
                  <p>{label.excluded}</p>
                  <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
                    {position.excludedAccounts.map(account => (
                      <li key={account.id} className="min-w-0">
                        <Link href={accountHref(account.id)} className={accountLink}>{account.name}</Link>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
      {interaction.obligations.length ? (
        <ul className="divide-y divide-line px-4">
          {interaction.obligations.map(item => (
            <li key={item.id} className="space-y-1 py-3 text-sm">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <Link href={accountHref(item.account.id)} className={accountLink}>{item.account.name}</Link>
                <span className="text-ink-soft">
                  <time dateTime={item.dueOn}>{dates.format(new Date(`${item.dueOn}T00:00:00Z`))}</time>
                  {" · "}{label[item.status]}
                </span>
              </div>
              <dl className="flex flex-wrap gap-x-4 gap-y-1">
                <div>
                  <dt className="text-xs text-ink-soft">{item.account.kind === "loan" ? label.installment : label.remaining}</dt>
                  <dd className="figure font-semibold">{item.amount?.formatted ?? label.notSet}</dd>
                </div>
                {item.paid.amountMinor > 0 ? (
                  <div>
                    <dt className="text-xs text-ink-soft">{label.paidAmount}</dt>
                    <dd className="figure font-semibold">{item.paid.formatted}</dd>
                  </div>
                ) : null}
              </dl>
            </li>
          ))}
        </ul>
      ) : null}
      {interaction.hasMore ? <p className="px-4 pb-2 text-xs text-ink-soft">{label.more}</p> : null}
      <Link href={interaction.accountHref} className="block border-t border-line px-4 py-3 text-sm font-medium text-sky-deep hover:bg-sky-wash">
        {label.openAccounts}
      </Link>
    </section>
  );
}
