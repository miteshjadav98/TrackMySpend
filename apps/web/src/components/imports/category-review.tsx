import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { components } from "@moneymoney/contracts";

import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { api, ApiError, unwrap } from "@/lib/api";
import { invalidateLedger, useQueryClient } from "@/lib/queries";

type Suggestion = components["schemas"]["CategorySuggestion"];

export function CategoryReview({ id, onDone }: { id: string; onDone: () => void }) {
  const client = useQueryClient();
  const toast = useToast();
  const [excluded, setExcluded] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const params = { path: { import_id: id } };
  const query = useQuery({
    queryKey: ["imports", id, "category-review"],
    queryFn: ({ signal }) => unwrap<Suggestion[]>(api.GET("/api/v1/imports/{import_id}/categories", { params, signal })),
    refetchOnWindowFocus: false,
  });
  const rows = query.data ?? [];
  const selected = rows.filter(row => !excluded.includes(row.transactionId));
  async function apply() {
    setBusy(true);
    setError("");
    try {
      const changes = selected.map(({ transactionId, categoryId }) => ({ transactionId, categoryId }));
      await unwrap(api.POST("/api/v1/imports/{import_id}/categories", { params, body: { changes } }));
      await invalidateLedger(client);
      toast(`Updated ${changes.length} categories`);
      onDone();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Could not update categories.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-col gap-3 py-4 text-sm">
      <p className="text-ink-soft">Review local merchant matches. Your edits and transfers stay unchanged.</p>
      {query.isPending ? <p>Checking categories…</p> : query.isError ? <p role="alert">{query.error.message}</p>
        : !rows.length ? <p>No new matches for this statement.</p> : (
          <>
            <label className="flex items-center gap-2 font-medium">
              <input type="checkbox" checked={selected.length === rows.length} disabled={busy}
                onChange={e => setExcluded(e.target.checked ? [] : rows.map(row => row.transactionId))} />
              Select all ({rows.length})
            </label>
            <div className="max-h-[44vh] divide-y divide-line overflow-y-auto">
              {rows.map(row => <label className="flex cursor-pointer items-center gap-3 py-2" key={row.transactionId}>
                <input type="checkbox" checked={!excluded.includes(row.transactionId)} disabled={busy}
                  onChange={e => setExcluded(e.target.checked ? excluded.filter(key => key !== row.transactionId) : [...excluded, row.transactionId])} />
                <span className="min-w-0">
                  <span className="block truncate font-medium">{row.merchant}</span>
                  <span className="text-xs text-ink-soft">{row.occurredOn} · {row.current} → <strong className="text-sky-deep">{row.suggested}</strong></span>
                </span>
              </label>)}
            </div>
          </>
        )}
      {error ? <p role="alert" className="text-danger">{error}</p> : null}
      <div className="flex flex-wrap justify-end gap-2">
        <Button size="sm" disabled={busy} onClick={onDone}>Back to imports</Button>
        {rows.length ? <Button size="sm" variant="primary" busy={busy} disabled={!selected.length || query.isFetching}
          onClick={apply}>Apply selected ({selected.length})</Button> : null}
      </div>
    </div>
  );
}
