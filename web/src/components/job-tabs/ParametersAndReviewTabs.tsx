import { memo } from "react";
import { Download, Plus, Save, Trash2 } from "lucide-react";
import type { CorrelationItem, ParameterItem, UserInputRow } from "../../types";

interface ParametersTabProps {
  paramMode: "csv" | "udv";
  onParamModeChange: (mode: "csv" | "udv") => void;
  paramRows: UserInputRow[];
  onParamRowsChange: (updater: (prev: UserInputRow[]) => UserInputRow[]) => void;
  suggestedInputs: UserInputRow[];
  activeParameters: ParameterItem[];
  usersCsvPreview: string;
  saving: boolean;
  onSave: () => void;
  onSaveMerged: (rows: UserInputRow[]) => void;
}

export const ParametersTab = memo(function ParametersTab({
  paramMode,
  onParamModeChange,
  paramRows,
  onParamRowsChange,
  suggestedInputs,
  activeParameters,
  usersCsvPreview,
  saving,
  onSave,
  onSaveMerged,
}: ParametersTabProps) {
  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-5 space-y-4 shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold text-sm">User Input Variables &amp; Parameterization</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Define variables to replace literal inputs with <code>{"${dp_field}"}</code> via CSV
              Data Set Config (<code>users.csv</code>) or Test Plan User Defined Variables.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={paramMode}
              onChange={(e) => onParamModeChange(e.target.value as "csv" | "udv")}
              aria-label="Parameterization mode"
              className="rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 px-3 py-1.5 text-xs"
            >
              <option value="csv">CSV Data Set (data/users.csv)</option>
              <option value="udv">User Defined Variables (TestPlan)</option>
            </select>
            <button
              type="button"
              onClick={() =>
                onParamRowsChange((prev) => [
                  ...prev,
                  { field: "", run1_value: "", run2_value: "", where_used: "" },
                ])
              }
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-white/[0.1] px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <Plus className="h-3.5 w-3.5" /> Add Variable
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={onSave}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-1.5 text-xs font-medium shadow-sm"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? "Saving..." : "Save & Regenerate JMX"}
            </button>
          </div>
        </div>

        <div className="overflow-x-auto border border-slate-200/80 dark:border-white/[0.08] rounded-lg">
          <table className="w-full text-sm">
            <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-3 py-2.5 text-left">Variable (field)</th>
                <th className="px-3 py-2.5 text-left">Run 1 Value</th>
                <th className="px-3 py-2.5 text-left">Run 2 Value</th>
                <th className="px-3 py-2.5 text-left">Where Used</th>
                <th className="px-3 py-2.5"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
              {paramRows.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-5 text-center text-xs text-slate-500">
                    No parameters configured yet. Add one above or pick from detected differing
                    inputs below.
                  </td>
                </tr>
              ) : (
                paramRows.map((row, idx) => (
                  <tr key={idx}>
                    <td className="p-2">
                      <input
                        value={row.field}
                        onChange={(e) =>
                          onParamRowsChange((prev) =>
                            prev.map((r, i) => (i === idx ? { ...r, field: e.target.value } : r))
                          )
                        }
                        placeholder="username"
                        className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs font-mono"
                      />
                    </td>
                    <td className="p-2">
                      <input
                        value={row.run1_value}
                        onChange={(e) =>
                          onParamRowsChange((prev) =>
                            prev.map((r, i) =>
                              i === idx ? { ...r, run1_value: e.target.value } : r
                            )
                          )
                        }
                        placeholder="Run 1 value"
                        className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs font-mono"
                      />
                    </td>
                    <td className="p-2">
                      <input
                        value={row.run2_value}
                        onChange={(e) =>
                          onParamRowsChange((prev) =>
                            prev.map((r, i) =>
                              i === idx ? { ...r, run2_value: e.target.value } : r
                            )
                          )
                        }
                        placeholder="Run 2 value"
                        className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs font-mono"
                      />
                    </td>
                    <td className="p-2">
                      <input
                        value={row.where_used}
                        onChange={(e) =>
                          onParamRowsChange((prev) =>
                            prev.map((r, i) =>
                              i === idx ? { ...r, where_used: e.target.value } : r
                            )
                          )
                        }
                        placeholder="POST /login"
                        className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs"
                      />
                    </td>
                    <td className="p-2 text-right">
                      <button
                        type="button"
                        onClick={() =>
                          onParamRowsChange((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="text-red-500 hover:text-red-700"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {suggestedInputs.length > 0 && (
          <div className="rounded-lg border border-amber-200 dark:border-amber-800/60 bg-amber-50/50 dark:bg-amber-950/20 p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-semibold text-amber-900 dark:text-amber-200">
                Detected Differing Inputs (Not Yet Parameterized)
              </div>
              <button
                type="button"
                disabled={saving}
                onClick={() => {
                  const merged = [...paramRows];
                  for (const sug of suggestedInputs) {
                    if (
                      !merged.some(
                        (p) => p.field === sug.field && p.run1_value === sug.run1_value
                      )
                    ) {
                      merged.push(sug);
                    }
                  }
                  onParamRowsChange(() => merged);
                  onSaveMerged(merged);
                }}
                className="rounded-lg bg-amber-600 hover:bg-amber-700 text-white px-3 py-1 text-xs font-medium"
              >
                Parameterize All &amp; Regenerate JMX
              </button>
            </div>
            <div className="flex flex-wrap gap-2">
              {suggestedInputs.map((sug, idx) => {
                const alreadyAdded = paramRows.some(
                  (p) => p.field === sug.field && p.run1_value === sug.run1_value
                );
                return (
                  <button
                    key={`${sug.field}_${idx}`}
                    type="button"
                    disabled={alreadyAdded}
                    onClick={() => onParamRowsChange((prev) => [...prev, sug])}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-300 dark:border-amber-700 bg-white dark:bg-slate-900 px-2.5 py-1 text-xs hover:bg-amber-100/60 disabled:opacity-40"
                  >
                    <Plus className="h-3 w-3 text-brand-600" />
                    <span className="font-mono font-semibold">{sug.field}</span>
                    <span className="text-slate-500">
                      ({sug.run1_value} / {sug.run2_value})
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
        <div className="px-4 py-3 border-b border-slate-200/80 dark:border-white/[0.06] text-xs font-semibold uppercase tracking-wider text-slate-500">
          Active Parameterized Variables in JMX ({activeParameters.length})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-4 py-3 text-left">Variable</th>
                <th className="px-4 py-3 text-left">Run 1</th>
                <th className="px-4 py-3 text-left">Run 2</th>
                <th className="px-4 py-3 text-left">Used In Requests</th>
                <th className="px-4 py-3 text-left">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
              {activeParameters.map((p) => (
                <tr key={p.id}>
                  <td className="px-4 py-2.5 font-mono text-xs font-semibold">
                    ${`{${p.field}}`}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs">{p.run1_value}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">{p.run2_value}</td>
                  <td className="px-4 py-2.5 text-xs">{p.used_in_requests.join(", ")}</td>
                  <td className="px-4 py-2.5 text-xs text-slate-500">{p.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {usersCsvPreview && (
        <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-4 shadow-card">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
            users.csv Preview
          </div>
          <pre className="text-xs font-mono bg-slate-100 dark:bg-[#090d16] p-3 rounded-lg overflow-x-auto">
            {usersCsvPreview}
          </pre>
        </div>
      )}
    </div>
  );
});

export const ReviewTab = memo(function ReviewTab({
  reviewItems,
  onPromote,
  onPatchStatus,
}: {
  reviewItems: CorrelationItem[];
  onPromote: (cid: string) => void;
  onPatchStatus: (cid: string, status: "approved" | "rejected") => void;
}) {
  return (
    <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
      {reviewItems.length === 0 ? (
        <div className="p-8 text-center text-sm text-slate-500">
          No unresolved or client-generated items require review.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-[11px] font-semibold uppercase tracking-wider text-slate-500 border-b border-slate-200/80 dark:border-white/[0.06]">
              <tr>
                <th className="px-4 py-3 text-left">Variable</th>
                <th className="px-4 py-3 text-left">Type</th>
                <th className="px-4 py-3 text-left">Suggested JMeter Function</th>
                <th className="px-4 py-3 text-left">Reason</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
              {reviewItems.map((item) => (
                <tr key={item.id}>
                  <td className="px-4 py-2.5 font-mono text-xs font-semibold">
                    {item.var_name}
                  </td>
                  <td className="px-4 py-2.5 text-xs">{item.correlation_type}</td>
                  <td className="px-4 py-2.5 font-mono text-xs">
                    {item.suggested_function || "-"}
                  </td>
                  <td className="px-4 py-2.5 text-xs text-slate-500">{item.reason}</td>
                  <td className="px-4 py-2.5 text-right space-x-2.5 whitespace-nowrap">
                    {item.correlation_type === "unknown" && (
                      <button
                        type="button"
                        onClick={() => onPromote(item.id)}
                        className="text-xs font-medium text-brand-600 dark:text-brand-400 hover:underline"
                      >
                        Make Parameter
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onPatchStatus(item.id, "approved")}
                      className="text-xs font-medium text-emerald-600 hover:underline"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => onPatchStatus(item.id, "rejected")}
                      className="text-xs font-medium text-red-600 hover:underline"
                    >
                      Reject
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
});

export const DownloadsTab = memo(function DownloadsTab({
  jobId,
  paramMode,
}: {
  jobId: string;
  paramMode: "csv" | "udv";
}) {
  const items = [
    {
      file: "bundle.zip",
      desc: "Full project folder: enhanced script/ (final.jmx + data/users.csv), recorded script/, & log/",
    },
    { file: "final.jmx", desc: "enhanced script/final.jmx (SCR01, T01_*, dc_*, dp_*)" },
    ...(paramMode !== "udv"
      ? [{ file: "users.csv", desc: "enhanced script/data/users.csv (CSV Data Set)" }]
      : []),
    { file: "report.html", desc: "Offline HTML correlation, filter & alignment report" },
    { file: "report.csv", desc: "Machine-readable correlation & parameter summary" },
  ];

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
      {items.map((item) => (
        <a
          key={item.file}
          href={`/api/jobs/${jobId}/download/${item.file}`}
          download={item.file}
          className="group rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-5 hover:border-brand-500 hover:shadow-elevated transition-all flex items-start justify-between gap-3 shadow-card"
        >
          <div>
            <div className="font-mono text-sm font-semibold group-hover:text-brand-600 dark:group-hover:text-brand-400">
              {item.file}
            </div>
            <div className="text-xs text-slate-500 dark:text-slate-400 mt-1.5 leading-relaxed">
              {item.desc}
            </div>
          </div>
          <Download className="h-5 w-5 text-brand-600 dark:text-brand-400 shrink-0 mt-0.5" />
        </a>
      ))}
    </div>
  );
});
