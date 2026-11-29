import { memo, useDeferredValue, useMemo, useState } from "react";
import { ArrowRightLeft, ChevronDown, ChevronRight, Plus, Trash2 } from "lucide-react";
import type { TransactionItem } from "../../types";

interface TransactionsTabProps {
  transactions: TransactionItem[];
  hasRecordedJmx?: boolean;
  recordedJmxMatched?: number | null;
  recordedJmxTotal?: number | null;
  onCreateTx: (name: string) => void;
  createPending: boolean;
  onRenameTx: (txId: string, name: string) => void;
  onDeleteTx: (txId: string) => void;
  onMoveRequest: (reqIdx: number, targetTxId: string) => void;
}

export const TransactionsTab = memo(function TransactionsTab({
  transactions,
  hasRecordedJmx,
  recordedJmxMatched,
  recordedJmxTotal,
  onCreateTx,
  createPending,
  onRenameTx,
  onDeleteTx,
  onMoveRequest,
}: TransactionsTabProps) {
  const [newTxName, setNewTxName] = useState("");
  const [txRename, setTxRename] = useState<Record<string, string>>({});
  const [activeMoveReq, setActiveMoveReq] = useState<number | null>(null);
  const [moveTargetTx, setMoveTargetTx] = useState("");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);

  const visibleTransactions = useMemo(() => {
    const q = deferredSearch.trim().toLowerCase();
    if (!q) return transactions;
    return transactions.filter(
      (tx) =>
        tx.name.toLowerCase().includes(q) ||
        tx.request_indices.some((idx) =>
          (tx.sampler_names[idx] || "").toLowerCase().includes(q)
        )
    );
  }, [transactions, deferredSearch]);

  return (
    <div className="space-y-4">
      {hasRecordedJmx && (
        <div className="rounded-xl border border-emerald-200 dark:border-emerald-800/70 bg-emerald-50/60 dark:bg-emerald-950/20 px-4 py-2.5 text-xs text-emerald-900 dark:text-emerald-200">
          Mapped Transaction Controllers from your uploaded non-correlated JMX
          {typeof recordedJmxMatched === "number" && typeof recordedJmxTotal === "number"
            ? ` (${recordedJmxMatched} kept requests matched across ${recordedJmxTotal} recorded samplers)`
            : ""}
          .
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!newTxName.trim()) return;
            onCreateTx(newTxName.trim());
            setNewTxName("");
          }}
          className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-3 flex flex-wrap items-center gap-2 shadow-card"
        >
          <input
            type="text"
            value={newTxName}
            onChange={(e) => setNewTxName(e.target.value)}
            placeholder="New transaction name (e.g. T03_Checkout)"
            className="flex-1 min-w-[180px] rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-1.5 text-xs"
          />
          <button
            type="submit"
            disabled={createPending}
            className="inline-flex items-center gap-1 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3 py-1.5 text-xs font-medium disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" /> New Transaction
          </button>
        </form>

        <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-3 flex items-center gap-2 shadow-card">
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter transactions or sampler endpoints..."
            className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-1.5 text-xs"
          />
        </div>
      </div>

      {visibleTransactions.map((tx) => {
        const isCollapsed = Boolean(collapsed[tx.id]);
        return (
          <div
            key={tx.id}
            className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-4 space-y-3 shadow-card cv-auto"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    setCollapsed((prev) => ({ ...prev, [tx.id]: !prev[tx.id] }))
                  }
                  aria-label={`Toggle ${tx.name}`}
                  className="p-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 rounded"
                >
                  {isCollapsed ? (
                    <ChevronRight className="h-4 w-4" />
                  ) : (
                    <ChevronDown className="h-4 w-4" />
                  )}
                </button>
                <input
                  value={txRename[tx.id] ?? tx.name}
                  onChange={(e) =>
                    setTxRename((prev) => ({ ...prev, [tx.id]: e.target.value }))
                  }
                  className="rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-2.5 py-1 text-sm font-semibold"
                />
                <button
                  type="button"
                  onClick={() => onRenameTx(tx.id, txRename[tx.id] ?? tx.name)}
                  className="rounded-lg border border-slate-200 dark:border-white/[0.1] px-2.5 py-1 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
                >
                  Rename
                </button>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs tabular-nums rounded-full bg-slate-100 dark:bg-white/[0.06] px-2.5 py-0.5 text-slate-600 dark:text-slate-300">
                  {tx.request_indices.length} samplers
                </span>
                {(transactions.length > 1 || tx.request_indices.length === 0) && (
                  <button
                    type="button"
                    aria-label={`Delete transaction ${tx.name}`}
                    onClick={() => onDeleteTx(tx.id)}
                    className="text-red-500 hover:text-red-700 p-1 rounded hover:bg-red-50 dark:hover:bg-red-950/30"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
              </div>
            </div>

            {!isCollapsed && (
              <ul className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                {tx.request_indices.map((reqIdx) => (
                  <li
                    key={reqIdx}
                    className="py-2 flex flex-wrap items-center justify-between gap-2"
                  >
                    <span className="font-mono text-xs text-slate-700 dark:text-slate-300">
                      [{reqIdx}] {tx.sampler_names[reqIdx] || `Request ${reqIdx}`}
                    </span>
                    {transactions.length > 1 && (
                      <div className="flex items-center gap-1.5">
                        {activeMoveReq === reqIdx ? (
                          <>
                            <select
                              value={moveTargetTx || tx.id}
                              onChange={(e) => setMoveTargetTx(e.target.value)}
                              className="rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 px-2 py-1 text-xs"
                            >
                              {transactions.map((opt) => (
                                <option key={opt.id} value={opt.id}>
                                  {opt.name}
                                </option>
                              ))}
                            </select>
                            <button
                              type="button"
                              onClick={() => {
                                onMoveRequest(reqIdx, moveTargetTx || tx.id);
                                setActiveMoveReq(null);
                              }}
                              className="rounded-lg bg-brand-600 text-white px-2.5 py-1 text-xs font-medium"
                            >
                              Apply
                            </button>
                            <button
                              type="button"
                              onClick={() => setActiveMoveReq(null)}
                              className="text-xs text-slate-500 px-1.5"
                            >
                              Cancel
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            onClick={() => {
                              setActiveMoveReq(reqIdx);
                              setMoveTargetTx(tx.id);
                            }}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-white/[0.1] px-2 py-1 text-xs hover:bg-slate-50 dark:hover:bg-slate-800"
                          >
                            <ArrowRightLeft className="h-3 w-3" /> Move
                          </button>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
});
