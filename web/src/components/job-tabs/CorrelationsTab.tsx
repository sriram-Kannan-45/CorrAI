import { memo, useDeferredValue, useEffect, useMemo, useState } from "react";
import { Check, Edit3, Plus, Trash2, X } from "lucide-react";
import type { AlignmentPair, CorrelationItem } from "../../types";
import { StatusBadge } from "../StatusBadge";
import { TableToolbar } from "./PaginatedTableControls";

const PAGE_SIZE = 50;

interface CorrelationsTabProps {
  correlations: CorrelationItem[];
  alignmentPairs: AlignmentPair[];
  onCreate: (payload: {
    var_name: string;
    source_request_index: number;
    extractor_type: string;
    expression: string;
    scope_target: string;
    sample_run1: string;
  }) => void;
  createPending: boolean;
  onPatch: (
    cid: string,
    payload: { status?: string; expression?: string; var_name?: string }
  ) => void;
  onDelete: (cid: string) => void;
}

export const CorrelationsTab = memo(function CorrelationsTab({
  correlations,
  alignmentPairs,
  onCreate,
  createPending,
  onPatch,
  onDelete,
}: CorrelationsTabProps) {
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [page, setPage] = useState(1);
  const [selectedCorr, setSelectedCorr] = useState<CorrelationItem | null>(null);
  const [editingCid, setEditingCid] = useState<string | null>(null);
  const [editExpr, setEditExpr] = useState("");
  const [editVar, setEditVar] = useState("");

  const [showAdd, setShowAdd] = useState(false);
  const [newVar, setNewVar] = useState("");
  const [newSrcIdx, setNewSrcIdx] = useState<number>(0);
  const [newType, setNewType] = useState("RegexExtractor");
  const [newExpr, setNewExpr] = useState("");
  const [newScope, setNewScope] = useState("body");
  const [newSample1, setNewSample1] = useState("");

  const sourceOptions = useMemo(
    () => alignmentPairs.filter((p) => p.run1_request !== null),
    [alignmentPairs]
  );

  useEffect(() => {
    if (sourceOptions.length > 0 && !sourceOptions.some((p) => p.run1_request?.index === newSrcIdx)) {
      setNewSrcIdx(sourceOptions[0].run1_request!.index);
    }
  }, [sourceOptions, newSrcIdx]);

  const filtered = useMemo(() => {
    const q = deferredSearch.trim().toLowerCase();
    if (!q) return correlations;
    return correlations.filter(
      (c) =>
        c.var_name.toLowerCase().includes(q) ||
        c.expression.toLowerCase().includes(q) ||
        c.source_request.toLowerCase().includes(q) ||
        c.status.toLowerCase().includes(q)
    );
  }, [correlations, deferredSearch]);

  const pageItems = useMemo(() => {
    const start = (page - 1) * PAGE_SIZE;
    return filtered.slice(start, start + PAGE_SIZE);
  }, [filtered, page]);

  const renderHighlightedSnippet = (c: CorrelationItem) => {
    const token = c.sample_run1;
    if (!c.context_snippet) return <span className="text-slate-400">No snippet captured.</span>;
    if (!token || !c.context_snippet.includes(token)) {
      return <code>{c.context_snippet}</code>;
    }
    const parts = c.context_snippet.split(token);
    return (
      <code>
        {parts[0]}
        <mark className="bg-amber-200 dark:bg-amber-700/70 px-1 rounded">{token}</mark>
        {parts.slice(1).join(token)}
      </code>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs text-slate-500 dark:text-slate-400">
          Create, edit, approve, reject, or delete dynamic correlations (<code>dc_*</code>).
        </div>
        <button
          type="button"
          onClick={() => setShowAdd((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-[#111827] px-3 py-1.5 text-xs font-medium shadow-card hover:bg-slate-50 dark:hover:bg-slate-800"
        >
          <Plus className="h-3.5 w-3.5 text-brand-600 dark:text-brand-400" /> Add Correlation
        </button>
      </div>

      {showAdd && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!newVar.trim() || !newExpr.trim()) return;
            onCreate({
              var_name: newVar.trim(),
              source_request_index: newSrcIdx,
              extractor_type: newType,
              expression: newExpr,
              scope_target: newScope,
              sample_run1: newSample1.trim(),
            });
            setShowAdd(false);
            setNewVar("");
            setNewExpr("");
            setNewSample1("");
          }}
          className="rounded-xl border border-brand-200 dark:border-brand-500/30 bg-white dark:bg-[#111827] p-4 grid grid-cols-1 md:grid-cols-3 gap-3 shadow-card"
        >
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">
              Variable Name (dc_*)
            </label>
            <input
              required
              value={newVar}
              onChange={(e) => setNewVar(e.target.value)}
              placeholder="dc_auth_token"
              className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-2.5 py-1.5 text-xs font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">Source Request</label>
            <select
              value={newSrcIdx}
              onChange={(e) => setNewSrcIdx(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 px-2.5 py-1.5 text-xs font-mono"
            >
              {sourceOptions.map((p) => (
                <option key={p.pair_index} value={p.run1_request!.index}>
                  [{p.run1_request!.index}] {p.run1_request!.method} {p.run1_request!.path}
                </option>
              ))}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">
                Extractor Type
              </label>
              <select
                value={newType}
                onChange={(e) => setNewType(e.target.value)}
                className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 px-2 py-1.5 text-xs"
              >
                <option value="RegexExtractor">Regex</option>
                <option value="JSONPostProcessor">JSONPath</option>
                <option value="HtmlExtractor">CSS / HTML</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Scope</label>
              <select
                value={newScope}
                onChange={(e) => setNewScope(e.target.value)}
                className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 px-2 py-1.5 text-xs"
              >
                <option value="body">Response Body</option>
                <option value="headers">Response Headers</option>
              </select>
            </div>
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs font-medium text-slate-500 mb-1">Expression</label>
            <input
              required
              value={newExpr}
              onChange={(e) => setNewExpr(e.target.value)}
              placeholder='$.token or "token":"(.+?)"'
              className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-2.5 py-1.5 text-xs font-mono"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-500 mb-1">
              Run 1 Sample (optional, auto-replaces)
            </label>
            <input
              value={newSample1}
              onChange={(e) => setNewSample1(e.target.value)}
              placeholder="abc123"
              className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-2.5 py-1.5 text-xs font-mono"
            />
          </div>
          <div className="md:col-span-3 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowAdd(false)}
              className="rounded-lg border border-slate-200 dark:border-white/[0.1] px-3 py-1.5 text-xs"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={createPending}
              className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-1.5 text-xs font-medium disabled:opacity-50"
            >
              {createPending ? "Creating..." : "Create & Rebuild JMX"}
            </button>
          </div>
        </form>
      )}

      <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
        <TableToolbar
          search={search}
          onSearchChange={(val) => {
            setSearch(val);
            setPage(1);
          }}
          placeholder="Filter correlations by variable, path, or status..."
          totalCount={correlations.length}
          filteredCount={filtered.length}
          page={page}
          pageSize={PAGE_SIZE}
          onPageChange={setPage}
        />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-[11px] font-semibold uppercase tracking-wider text-slate-500 border-b border-slate-200/80 dark:border-white/[0.06]">
              <tr>
                <th className="px-4 py-3 text-left">Variable</th>
                <th className="px-4 py-3 text-left">Source</th>
                <th className="px-4 py-3 text-left">Extractor / Expression</th>
                <th className="px-4 py-3 text-left">Samples (R1 / R2)</th>
                <th className="px-4 py-3 text-left">Conf</th>
                <th className="px-4 py-3 text-left">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
              {pageItems.map((c) => (
                <tr
                  key={c.id}
                  onClick={() => setSelectedCorr(c)}
                  className={`cursor-pointer transition-colors ${
                    selectedCorr?.id === c.id
                      ? "bg-brand-50/40 dark:bg-brand-500/10"
                      : "hover:bg-slate-50/60 dark:hover:bg-white/[0.02]"
                  }`}
                >
                  <td className="px-4 py-2.5 font-mono text-xs font-semibold">
                    {editingCid === c.id ? (
                      <input
                        value={editVar}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => setEditVar(e.target.value)}
                        className="rounded border border-slate-300 dark:border-slate-700 px-2 py-1 text-xs w-32 bg-transparent"
                      />
                    ) : (
                      `\${${c.var_name}}`
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-xs">{c.source_request || "-"}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {editingCid === c.id ? (
                      <input
                        value={editExpr}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => setEditExpr(e.target.value)}
                        className="rounded border border-slate-300 dark:border-slate-700 px-2 py-1 text-xs w-56 bg-transparent"
                      />
                    ) : (
                      <span>
                        {c.extractor_type ? `${c.extractor_type}: ` : ""}
                        {c.expression || c.suggested_function || "-"}
                        {c.extractor_type && c.match_count_run1 != null && (
                          <span className="ml-1.5 text-[10px] font-sans text-slate-500">
                            (Match #{c.match_number}, Count: {c.match_count_run1}
                            {c.match_count_run2 != null &&
                            c.match_count_run2 !== c.match_count_run1
                              ? `/${c.match_count_run2}`
                              : ""}
                            )
                          </span>
                        )}
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {c.sample_run1} / {c.sample_run2}
                  </td>
                  <td className="px-4 py-2.5 text-xs tabular-nums">
                    {(c.confidence * 100).toFixed(0)}%
                  </td>
                  <td className="px-4 py-2.5">
                    <StatusBadge status={c.status} />
                  </td>
                  <td
                    className="px-4 py-2.5 text-right space-x-1 whitespace-nowrap"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {editingCid === c.id ? (
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => {
                            onPatch(c.id, { var_name: editVar, expression: editExpr });
                            setEditingCid(null);
                          }}
                          className="rounded bg-brand-600 text-white px-2.5 py-1 text-xs font-medium"
                        >
                          Save
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingCid(null)}
                          className="rounded border border-slate-300 dark:border-slate-700 px-2 py-1 text-xs"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <>
                        <button
                          type="button"
                          title="Approve"
                          onClick={() => onPatch(c.id, { status: "approved" })}
                          className="p-1 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-500/10 rounded"
                        >
                          <Check className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          title="Reject"
                          onClick={() => onPatch(c.id, { status: "rejected" })}
                          className="p-1 text-amber-600 hover:bg-amber-50 dark:hover:bg-amber-500/10 rounded"
                        >
                          <X className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          title="Edit expression"
                          onClick={() => {
                            setEditingCid(c.id);
                            setEditExpr(c.expression);
                            setEditVar(c.var_name);
                          }}
                          className="p-1 text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 rounded"
                        >
                          <Edit3 className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          title="Delete correlation"
                          aria-label={`Delete correlation ${c.var_name}`}
                          onClick={() => {
                            if (selectedCorr?.id === c.id) setSelectedCorr(null);
                            onDelete(c.id);
                          }}
                          className="p-1 text-red-600 hover:bg-red-50 dark:hover:bg-red-500/10 rounded"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {selectedCorr && (
        <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-4 space-y-2 shadow-card">
          <div className="flex items-center justify-between gap-2">
            <div className="text-sm font-semibold">
              Response Snippet for <code>${`{${selectedCorr.var_name}}`}</code>
            </div>
            <span className="text-xs text-slate-500">{selectedCorr.reason}</span>
          </div>
          <div className="rounded-lg bg-slate-100 dark:bg-[#090d16] p-3 text-xs overflow-x-auto font-mono">
            {renderHighlightedSnippet(selectedCorr)}
          </div>
        </div>
      )}
    </div>
  );
});
