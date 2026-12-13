"use client";

import type {
  AccountView,
  CategoryView,
  FriendDetail,
  FriendInviteView,
  FriendView,
  ImportDetail,
  ImportSummary,
  RowStatus,
  ConversationDetail,
  ConversationPage,
  MerchantRulePage,
  NoticeList,
  UnreadCount,
  MeView,
  ReportOverview,
  SettlementView,
  SharedExpenseView,
  SpendingSummary,
  TransactionPage,
  TransactionType,
} from "@moneymoney/contracts";
import {
  type QueryClient,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { api, unwrap } from "@/lib/api";
import type { ReportQuery } from "@/lib/report-filters";

export const keys = {
  me: ["me"] as const,
  voiceConfig: ["voice-config"] as const,
  conversations: ["conversations"] as const,
  conversation: (id: string) => ["conversation", id] as const,
  summary: (period: string) => ["summary", period] as const,
  report: (filters: ReportQuery) => ["reports", filters] as const,
  categories: ["categories"] as const,
  accounts: (includeArchived: boolean) => ["accounts", { includeArchived }] as const,
  transactions: (filters: TransactionFilters) => ["transactions", filters] as const,
  friends: ["friends"] as const,
  archivedFriends: ["friends", "archived"] as const,
  // Under the friends key, so changing friends also refreshes every friend's page.
  friend: (id: string) => ["friends", id] as const,
  friendSettlements: (id: string) => ["friends", id, "settlements"] as const,
  friendInvites: ["friend-invites"] as const,
  notices: ["notices"] as const,
  sharedExpense: (id: string) => ["shared-expense", id] as const,
  merchantRules: (search: string) => ["merchant-rules", search] as const,
  imports: ["imports"] as const,
  // Under the imports key, so refreshing the imports list also refreshes an open preview.
  import: (id: string, status: string, offset: number, limit: number) => ["imports", id, status, offset, limit] as const,
};

/** Anything that changes money: refresh every view that shows totals or rows. */
export function invalidateLedger(client: QueryClient): Promise<unknown> {
  return Promise.all([
    client.invalidateQueries({ queryKey: ["accounts"] }),
    client.invalidateQueries({ queryKey: ["summary"] }),
    client.invalidateQueries({ queryKey: ["reports"] }),
    client.invalidateQueries({ queryKey: ["transactions"] }),
    client.invalidateQueries({ queryKey: ["shared-expense"] }),
    client.invalidateQueries({ queryKey: keys.categories }),
    // Every save can teach or use a merchant rule.
    client.invalidateQueries({ queryKey: ["merchant-rules"] }),
    // Importing or undoing a statement changes what the imports list and previews show.
    client.invalidateQueries({ queryKey: keys.imports }),
  ]);
}

export function useMe() {
  return useQuery({
    queryKey: keys.me,
    queryFn: () => unwrap<MeView>(api.GET("/api/v1/me")),
    staleTime: 5 * 60_000,
  });
}

export function useVoiceConfig() {
  return useQuery({
    queryKey: keys.voiceConfig,
    queryFn: () => unwrap(api.GET("/api/v1/voice/config")),
    staleTime: 30_000,
    retry: false,
  });
}

export function useConversations() {
  return useQuery({
    queryKey: keys.conversations,
    queryFn: () =>
      unwrap<ConversationPage>(api.GET("/api/v1/conversations", { params: { query: { limit: 30 } } })),
  });
}

export function useConversation(id: string) {
  return useQuery({
    queryKey: keys.conversation(id),
    queryFn: () =>
      unwrap<ConversationDetail>(
        api.GET("/api/v1/conversations/{conversation_id}", {
          params: { path: { conversation_id: id } },
        }),
      ),
  });
}

export function useSummary(period = "this_month") {
  return useQuery({
    queryKey: keys.summary(period),
    queryFn: () =>
      unwrap<SpendingSummary>(
        api.GET("/api/v1/reports/summary", {
          params: { query: { period: period as "this_month" } },
        }),
      ),
  });
}

/** Report values are computed and formatted by the API, and refreshed with the ledger. */
export function useReport(filters: ReportQuery) {
  return useQuery({
    queryKey: keys.report(filters),
    queryFn: ({ signal }) =>
      unwrap<ReportOverview>(
        api.GET("/api/v1/reports/overview", { params: { query: filters }, signal }),
      ),
  });
}

export function useCategories() {
  return useQuery({
    queryKey: keys.categories,
    queryFn: () => unwrap<CategoryView[]>(api.GET("/api/v1/categories")),
    staleTime: 10 * 60_000,
  });
}

/** The user's accounts, active first: only active ones unless `includeArchived` is set. */
export const creditCardBillsKey = ["accounts", "credit-card-bills"] as const;
export const accountOverviewKey = ["accounts", "overview"] as const;

export function useAccounts(includeArchived = false) {
  return useQuery({
    queryKey: keys.accounts(includeArchived),
    queryFn: () =>
      unwrap<AccountView[]>(api.GET("/api/v1/accounts", { params: { query: { includeArchived } } })),
  });
}

/**
 * After any account change: refresh every account list (with and without archived ones), and
 * the transactions, which show each row's account name.
 */
export function invalidateAccounts(client: QueryClient): Promise<unknown> {
  return Promise.all([
    client.invalidateQueries({ queryKey: ["accounts"] }),
    client.invalidateQueries({ queryKey: ["transactions"] }),
  ]);
}

export interface TransactionFilters {
  type?: TransactionType;
  categoryId?: string;
  accountId?: string;
  from?: string;
  to?: string;
  q?: string;
  currency?: string;
  merchantKey?: string;
  otherMerchants?: boolean;
  uncategorized?: boolean;
}

export function useTransactions(filters: TransactionFilters) {
  return useInfiniteQuery({
    queryKey: keys.transactions(filters),
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      unwrap<TransactionPage>(
        api.GET("/api/v1/transactions", {
          params: {
            query: {
              type: filters.type,
              categoryId: filters.categoryId,
              accountId: filters.accountId,
              from: filters.from,
              to: filters.to,
              q: filters.q || undefined,
              currency: filters.currency,
              merchantKey: filters.merchantKey,
              otherMerchants: filters.otherMerchants,
              uncategorized: filters.uncategorized,
              limit: 50,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
}

/** The merchant rules MoneyMoney has learned, most recently used first. */
export function useMerchantRules(search: string) {
  return useInfiniteQuery({
    queryKey: keys.merchantRules(search),
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      unwrap<MerchantRulePage>(
        api.GET("/api/v1/merchant-rules", {
          params: { query: { q: search || undefined, limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
}

/** The user's statement imports, newest first (previews waiting to be saved, saved, undone). */
export function useImports(enabled = true) {
  return useQuery({
    queryKey: keys.imports,
    enabled,
    queryFn: () => unwrap<ImportSummary[]>(api.GET("/api/v1/imports")),
  });
}

/** One import with its layout and a page of preview rows, optionally filtered by status. */
export function useImport(id: string | null, status: RowStatus | "", offset: number, limit: number) {
  return useQuery({
    queryKey: keys.import(id ?? "", status, offset, limit),
    enabled: id !== null,
    queryFn: () =>
      unwrap<ImportDetail>(
        api.GET("/api/v1/imports/{import_id}", {
          params: {
            path: { import_id: id ?? "" },
            query: { status: status || undefined, offset, limit },
          },
        }),
      ),
  });
}

export { useQueryClient };


/** The user's friends list. */
export function useFriends() {
  return useQuery({
    queryKey: keys.friends,
    queryFn: () => unwrap<FriendView[]>(api.GET("/api/v1/friends")),
  });
}

/** The settlements with one friend from the user's side, with the account each is tagged with. */
export function useFriendSettlements(id: string) {
  return useQuery({
    queryKey: keys.friendSettlements(id),
    queryFn: () =>
      unwrap<SettlementView[]>(api.GET("/api/v1/settlements", { params: { query: { friendId: id } } })),
  });
}

/** Friends the user removed, which can be brought back. */
export function useArchivedFriends() {
  return useQuery({
    queryKey: keys.archivedFriends,
    queryFn: () =>
      unwrap<FriendView[]>(api.GET("/api/v1/friends", { params: { query: { archived: true } } })),
  });
}

/** One friend with their balances and the shared expenses and settlements between you. */
export function useFriendDetail(id: string) {
  return useQuery({
    queryKey: keys.friend(id),
    queryFn: () =>
      unwrap<FriendDetail>(
        api.GET("/api/v1/friends/{friend_id}", { params: { path: { friend_id: id } } }),
      ),
  });
}

/** Friend invites sent to the user, waiting for an answer. */
export function useFriendInvites() {
  return useQuery({
    queryKey: keys.friendInvites,
    queryFn: () => unwrap<FriendInviteView[]>(api.GET("/api/v1/friend-invites")),
  });
}

/** After any friend or invite change: both lists can move (accepting adds a friend). */
export function invalidateFriends(client: QueryClient): Promise<unknown> {
  return Promise.all([
    client.invalidateQueries({ queryKey: ["accounts"] }),
    client.invalidateQueries({ queryKey: keys.friends }),
    client.invalidateQueries({ queryKey: keys.friendInvites }),
  ]);
}

/** One shared expense the user recorded: the total, the payer and every share. */
export function useSharedExpense(id: string | null) {
  return useQuery({
    queryKey: keys.sharedExpense(id ?? ""),
    enabled: id !== null,
    queryFn: () =>
      unwrap<SharedExpenseView>(
        api.GET("/api/v1/shared-expenses/{shared_expense_id}", {
          params: { path: { shared_expense_id: id ?? "" } },
        }),
      ),
  });
}

/** The "Shared with you" notices and how many are unread. The nav badge and the cards share it. */
export function useNotices() {
  return useQuery({
    queryKey: keys.notices,
    queryFn: () => unwrap<NoticeList>(api.GET("/api/v1/notices", { params: { query: { limit: 20 } } })),
  });
}

/** Mark notices read (every unread one when no ids are given), then refresh the count. */
export async function markNoticesRead(client: QueryClient, ids?: string[]): Promise<void> {
  await unwrap<UnreadCount>(api.POST("/api/v1/notices/read", { body: { ids: ids ?? null } }));
  await client.invalidateQueries({ queryKey: keys.notices });
}
