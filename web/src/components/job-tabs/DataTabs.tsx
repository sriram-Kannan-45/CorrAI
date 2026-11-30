import { memo, useDeferredValue, useMemo, useState } from "react";
import { RotateCcw } from "lucide-react";
import type { AlignmentResult, FilteredItem } from "../../types";
import { TableToolbar } from "./PaginatedTableControls";

const PAGE_SIZE = 50;

export const FilteredTab = memo(function FilteredTab({
  filtered,
  onRestore,
}: {
  filtered: FilteredItem[];
  onRestore: (idx: number) => void;
}) {
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [page, setPage] = useState(1);

  const items = useMemo(() => {
    const q = deferredSearch.trim().toLowerCase();
    if (!q) return filtered;
    return filtered.filter(
      (f) =>
        f.url.toLowerCase().includes(q) ||
        f.method.toLowerCase().includes(q) ||
        f.rule.toLowerCase().includes(q) ||
        f.reason.toLowerCase().includes(q)
    );
  }, [filtered, deferredSearch]);

  const pageItems = useMemo(() => {
    const start = (page - 1) * PAGE_SIZE;
    return items.slice(start, start + PAGE_SIZE);
  }, [items, page]);

  return (
    <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
      <TableToolbar
        search={search}
        onSearchChange={(val) => {
          setSearch(val);
          setPage(1);
        }}
        placeholder="Search filtered URL, method, or rule..."
        totalCount={filtered.length}
        filteredCount={items.length}
        page={page}
        pageSize={PAGE_SIZE}
        onPageChange={setPage}
      />
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-[11px] font-semibold uppercase tracking-wider text-slate-500 border-b border-slate-200/80 dark:border-white/[0.06]">
            <tr>
              <th className="px-4 py-3 text-left">Method</th>
              <th className="px-4 py-3 text-left">URL</th>
              <th className="px-4 py-3 text-left">Rule</th>
              <th className="px-4 py-3 text-left">Reason</th>
              <th className="px-4 py-3 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
            {pageItems.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-xs text-slate-500">
                  No filtered requests match.
                </td>
              </tr>
            ) : (
              pageItems.map((f) => (
                <tr key={f.index} className="hover:bg-slate-50/60 dark:hover:bg-white/[0.02]">
                  <td className="px-4 py-2.5 font-mono text-xs font-medium">{f.method}</td>
                  <td className="px-4 py-2.5 font-mono text-xs truncate max-w-md" title={f.url}>
                    {f.url}
                  </td>
                  <td className="px-4 py-2.5 text-xs">{f.rule}</td>
                  <td className="px-4 py-2.5 text-xs text-slate-500">{f.reason}</td>
                  <td className="px-4 py-2.5 text-right">
                    <button
                      type="button"
                      onClick={() => onRestore(f.index)}
                      className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 dark:text-brand-400 hover:underline"
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> Restore
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
});

export const AlignmentTab = memo(function AlignmentTab({
  alignment,
}: {
  alignment: AlignmentResult;
}) {
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [page, setPage] = useState(1);

  const items = useMemo(() => {
    const q = deferredSearch.trim().toLowerCase();
    if (!q) return alignment.pairs;
    return alignment.pairs.filter(
      (p) =>
        (p.run1_request?.path || "").toLowerCase().includes(q) ||
        (p.run2_request?.path || "").toLowerCase().includes(q) ||
        p.match_type.toLowerCase().includes(q)
    );
  }, [alignment.pairs, deferredSearch]);

  const pageItems = useMemo(() => {
    const start = (page - 1) * PAGE_SIZE;
    return items.slice(start, start + PAGE_SIZE);
  }, [items, page]);

  return (
    <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
      <TableToolbar
        search={search}
        onSearchChange={(val) => {
          setSearch(val);
          setPage(1);
        }}
        placeholder="Search aligned endpoint path or match type..."
        totalCount={alignment.pairs.length}
        filteredCount={items.length}
        page={page}
        pageSize={PAGE_SIZE}
        onPageChange={setPage}
      />
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-[11px] font-semibold uppercase tracking-wider text-slate-500 border-b border-slate-200/80 dark:border-white/[0.06]">
            <tr>
              <th className="px-4 py-3 text-left">Pair</th>
              <th className="px-4 py-3 text-left">Run 1</th>
              <th className="px-4 py-3 text-left">Run 2</th>
              <th className="px-4 py-3 text-left">Match</th>
              <th className="px-4 py-3 text-left">Confidence</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
            {pageItems.map((p) => {
              const unmatched = p.run1_index === null || p.run2_index === null;
              return (
                <tr
                  key={p.pair_index}
                  className={
                    unmatched
                      ? "bg-amber-50/60 dark:bg-amber-950/20"
                      : "hover:bg-slate-50/60 dark:hover:bg-white/[0.02]"
                  }
                >
                  <td className="px-4 py-2.5 text-xs tabular-nums text-slate-500">
                    #{p.pair_index}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {p.run1_request
                      ? `[${p.run1_request.index}] ${p.run1_request.method} ${p.run1_request.path}`
                      : "Unmatched"}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {p.run2_request
                      ? `[${p.run2_request.index}] ${p.run2_request.method} ${p.run2_request.path}`
                      : "Unmatched"}
                  </td>
                  <td className="px-4 py-2.5 text-xs">{p.match_type}</td>
                  <td className="px-4 py-2.5 text-xs tabular-nums">
                    {(p.confidence * 100).toFixed(0)}%
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
});
