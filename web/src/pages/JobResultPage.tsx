import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import {
  Check,
  X,
  Edit3,
  Download,
  RefreshCw,
  Trash2,
  RotateCcw,
  ArrowRightLeft,
  Plus,
  Save,
} from "lucide-react";
import { api } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/Toast";
import type { CorrelationItem, UserInputRow } from "../types";

type TabId =
  | "summary"
  | "filtered"
  | "alignment"
  | "correlations"
  | "parameters"
  | "transactions"
  | "review"
  | "downloads";

export function JobResultPage() {
  const { jobId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { pushToast } = useToast();

  const [tab, setTab] = useState<TabId>("summary");
  const [selectedCorr, setSelectedCorr] = useState<CorrelationItem | null>(null);
  const [editingCid, setEditingCid] = useState<string | null>(null);
  const [editExpr, setEditExpr] = useState("");
  const [editVar, setEditVar] = useState("");
  const [moveTargets, setMoveTargets] = useState<Record<number, string>>({});
  const [txRename, setTxRename] = useState<Record<string, string>>({});
  const [paramRows, setParamRows] = useState<UserInputRow[]>([]);
  const [paramMode, setParamMode] = useState<"csv" | "udv">("csv");
  const [showAddCorr, setShowAddCorr] = useState(false);
  const [newCorrVar, setNewCorrVar] = useState("");
  const [newCorrSrcIdx, setNewCorrSrcIdx] = useState<number>(0);
  const [newCorrType, setNewCorrType] = useState("RegexExtractor");
  const [newCorrExpr, setNewCorrExpr] = useState("");
  const [newCorrScope, setNewCorrScope] = useState("body");
  const [newCorrSample1, setNewCorrSample1] = useState("");
  const [newCorrSample2, setNewCorrSample2] = useState("");
  const [newTxName, setNewTxName] = useState("");

  const { data: job, isLoading } = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => api.getJob(jobId),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 500 : false),
  });

  useEffect(() => {
    if (!job) return;
    setParamMode(job.param_mode === "udv" ? "udv" : "csv");
    const cfgInputs = (job.config?.user_inputs as UserInputRow[] | undefined) || [];
    setParamRows(cfgInputs);
    const firstReq = job.alignment?.pairs?.find((p) => p.run1_request !== null)?.run1_request;
    if (firstReq) {
      setNewCorrSrcIdx(firstReq.index);
    }
  }, [job]);

  const { data: correlations = [] } = useQuery({
    queryKey: ["correlations", jobId],
    queryFn: () => api.listCorrelations(jobId),
    enabled: Boolean(jobId),
  });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["job", jobId] });
    queryClient.invalidateQueries({ queryKey: ["correlations", jobId] });
    queryClient.invalidateQueries({ queryKey: ["jobs"] });
  };

  const patchCorrMutation = useMutation({
    mutationFn: ({
      cid,
      payload,
    }: {
      cid: string;
      payload: { status?: string; expression?: string; var_name?: string };
    }) => api.patchCorrelation(jobId, cid, payload),
    onSuccess: () => {
      refresh();
      setEditingCid(null);
      pushToast("success", "Correlation updated. Click Regenerate JMX to rebuild artifacts.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const regenMutation = useMutation({
    mutationFn: () => api.regenerateJob(jobId),
    onSuccess: () => {
      refresh();
      pushToast("success", "Regenerated final.jmx, users.csv, and reports.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const restoreMutation = useMutation({
    mutationFn: (idx: number) => api.restoreFiltered(jobId, idx),
    onSuccess: () => {
      refresh();
      pushToast("info", "Restored request and queued pipeline re-run.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const moveMutation = useMutation({
    mutationFn: ({ reqIdx, targetTxId }: { reqIdx: number; targetTxId: string }) =>
      api.moveTransactionRequest(jobId, reqIdx, targetTxId),
    onSuccess: () => {
      refresh();
      pushToast("success", "Request moved and JMX regenerated.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const renameTxMutation = useMutation({
    mutationFn: ({ txId, name }: { txId: string; name: string }) =>
      api.renameTransaction(jobId, txId, name),
    onSuccess: () => {
      refresh();
      pushToast("success", "Transaction renamed.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const deleteMutation = useMutation({
    mutationFn: () => api.deleteJob(jobId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      pushToast("success", "Job deleted.");
      navigate("/jobs");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const createCorrMutation = useMutation({
    mutationFn: () =>
      api.createCorrelation(jobId, {
        var_name: newCorrVar.trim(),
        source_request_index: newCorrSrcIdx,
        extractor_type: newCorrType,
        expression: newCorrExpr,
        scope_target: newCorrScope,
        sample_run1: newCorrSample1.trim(),
        sample_run2: newCorrSample2.trim(),
      }),
    onSuccess: (created) => {
      refresh();
      setShowAddCorr(false);
      setNewCorrVar("");
      setNewCorrExpr("");
      setNewCorrSample1("");
      setNewCorrSample2("");
      pushToast("success", `Created correlation \${${created.var_name}} and rebuilt JMX.`);
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const deleteCorrMutation = useMutation({
    mutationFn: (cid: string) => api.deleteCorrelation(jobId, cid),
    onSuccess: () => {
      setSelectedCorr(null);
      refresh();
      pushToast("success", "Correlation deleted and JMX regenerated.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const createTxMutation = useMutation({
    mutationFn: (name: string) => api.createTransaction(jobId, name),
    onSuccess: () => {
      refresh();
      setNewTxName("");
      pushToast("success", "Transaction created.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const deleteTxMutation = useMutation({
    mutationFn: (txId: string) => api.deleteTransaction(jobId, txId),
    onSuccess: () => {
      refresh();
      pushToast("success", "Transaction deleted and JMX regenerated.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const saveParamsMutation = useMutation({
    mutationFn: () => api.updateParameters(jobId, { user_inputs: paramRows, param_mode: paramMode }),
    onSuccess: () => {
      refresh();
      pushToast("success", "Parameters saved and final.jmx / users.csv regenerated.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const promoteMutation = useMutation({
    mutationFn: (cid: string) => api.promoteCorrelation(jobId, cid),
    onSuccess: () => {
      refresh();
      pushToast("success", "Converted to Parameter and regenerated JMX + users.csv.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  if (isLoading || !job) {
    return <div className="p-8 text-sm text-slate-500">Loading job details...</div>;
  }

  const reviewItems = correlations.filter((c) => c.status === "needs_review");
  const tabs: { id: TabId; label: string }[] = [
    { id: "summary", label: "Summary" },
    { id: "filtered", label: `Filtered (${job.filtered.length})` },
    { id: "alignment", label: "Alignment" },
    { id: "correlations", label: `Correlations (${correlations.length})` },
    { id: "parameters", label: `Parameters (${job.parameters.length})` },
    { id: "transactions", label: `Transactions (${job.transactions.length})` },
    { id: "review", label: `Needs Review (${reviewItems.length})` },
    { id: "downloads", label: "Downloads" },
  ];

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
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold tracking-tight font-mono">Job {job.id}</h1>
            <StatusBadge status={job.status} />
            <StatusBadge status={job.mode} />
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Stage: {job.stage} • Created {new Date(job.created_at).toLocaleString()}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => regenMutation.mutate()}
            disabled={regenMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-2 text-sm font-medium"
          >
            <RefreshCw className="h-4 w-4" /> Regenerate JMX
          </button>
          <button
            type="button"
            onClick={() => deleteMutation.mutate()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-red-300 dark:border-red-800 text-red-700 dark:text-red-300 px-3 py-2 text-sm hover:bg-red-50 dark:hover:bg-red-950/30"
          >
            <Trash2 className="h-4 w-4" /> Delete Job
          </button>
        </div>
      </div>

      {job.error_message && (
        <div className="rounded-xl border border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950/30 p-4 text-sm text-red-900 dark:text-red-100 whitespace-pre-wrap">
          {job.error_message}
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-slate-200 dark:border-slate-800 flex gap-1 overflow-x-auto">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-2 text-sm font-medium border-b-2 whitespace-nowrap transition ${
              tab === t.id
                ? "border-brand-600 text-brand-600 dark:text-brand-400"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "summary" && job.summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          {[
            { label: "Requests Kept", val: `${job.summary.requests_kept} / ${job.summary.requests_total}` },
            { label: "Static/3rd-Party Filtered", val: job.summary.requests_filtered },
            { label: "Approved Correlations", val: `${job.summary.correlations_approved} / ${job.summary.correlations_total}` },
            { label: "Parameters (users.csv)", val: job.summary.parameters_count },
            { label: "Transactions", val: job.summary.transactions_count },
            { label: "Needs Review", val: job.summary.needs_review_count },
            { label: "Alignment Confidence", val: `${(job.summary.alignment_confidence * 100).toFixed(0)}%` },
            {
              label: "Default Host",
              val: job.summary.default_host
                ? `${job.summary.default_protocol || "http"}://${job.summary.default_host}${job.summary.default_port ? `:${job.summary.default_port}` : ""}`
                : "Mixed",
            },
          ].map((card) => (
            <div
              key={card.label}
              className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm"
            >
              <div className="text-xs text-slate-500">{card.label}</div>
              <div className="text-xl font-bold mt-1">{card.val}</div>
            </div>
          ))}
        </div>
      )}

      {tab === "filtered" && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 dark:bg-slate-800 text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3 text-left">Method</th>
                <th className="px-4 py-3 text-left">URL</th>
                <th className="px-4 py-3 text-left">Rule</th>
                <th className="px-4 py-3 text-left">Reason</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {job.filtered.map((f) => (
                <tr key={f.index}>
                  <td className="px-4 py-2.5 font-mono text-xs">{f.method}</td>
                  <td className="px-4 py-2.5 font-mono text-xs truncate max-w-md">{f.url}</td>
                  <td className="px-4 py-2.5 text-xs">{f.rule}</td>
                  <td className="px-4 py-2.5 text-xs text-slate-500">{f.reason}</td>
                  <td className="px-4 py-2.5 text-right">
                    <button
                      type="button"
                      onClick={() => restoreMutation.mutate(f.index)}
                      className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline"
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> Restore
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "alignment" && job.alignment && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 dark:bg-slate-800 text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3 text-left">Pair</th>
                <th className="px-4 py-3 text-left">Run 1</th>
                <th className="px-4 py-3 text-left">Run 2</th>
                <th className="px-4 py-3 text-left">Match</th>
                <th className="px-4 py-3 text-left">Confidence</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {job.alignment.pairs.map((p) => {
                const unmatched = p.run1_index === null || p.run2_index === null;
                return (
                  <tr
                    key={p.pair_index}
                    className={unmatched ? "bg-amber-50/70 dark:bg-amber-950/20" : ""}
                  >
                    <td className="px-4 py-2.5 text-xs">#{p.pair_index}</td>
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
                    <td className="px-4 py-2.5 text-xs">{(p.confidence * 100).toFixed(0)}%</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {tab === "correlations" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs text-slate-500">
              Create, edit, approve, reject, or delete dynamic correlations (<code>DC_*</code>).
            </div>
            <button
              type="button"
              onClick={() => setShowAddCorr((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <Plus className="h-3.5 w-3.5 text-brand-600" /> Add Correlation
            </button>
          </div>

          {showAddCorr && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!newCorrVar.trim() || !newCorrExpr.trim()) return;
                createCorrMutation.mutate();
              }}
              className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 grid grid-cols-1 md:grid-cols-3 gap-3"
            >
              <div>
                <label className="block text-xs font-medium text-slate-500 mb-1">
                  Variable Name (DC_*)
                </label>
                <input
                  required
                  value={newCorrVar}
                  onChange={(e) => setNewCorrVar(e.target.value)}
                  placeholder="DC_authToken"
                  className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2.5 py-1.5 text-xs font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-500 mb-1">
                  Source Request
                </label>
                <select
                  value={newCorrSrcIdx}
                  onChange={(e) => setNewCorrSrcIdx(Number(e.target.value))}
                  className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs font-mono"
                >
                  {(job.alignment?.pairs || [])
                    .filter((p) => p.run1_request !== null)
                    .map((p) => (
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
                    value={newCorrType}
                    onChange={(e) => setNewCorrType(e.target.value)}
                    className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 py-1.5 text-xs"
                  >
                    <option value="RegexExtractor">Regex</option>
                    <option value="JSONPostProcessor">JSONPath</option>
                    <option value="HtmlExtractor">CSS / HTML</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-500 mb-1">Scope</label>
                  <select
                    value={newCorrScope}
                    onChange={(e) => setNewCorrScope(e.target.value)}
                    className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 py-1.5 text-xs"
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
                  value={newCorrExpr}
                  onChange={(e) => setNewCorrExpr(e.target.value)}
                  placeholder='$.token or "token":"(.+?)"'
                  className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2.5 py-1.5 text-xs font-mono"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-500 mb-1">
                  Run 1 Sample (optional, auto-replaces)
                </label>
                <input
                  value={newCorrSample1}
                  onChange={(e) => setNewCorrSample1(e.target.value)}
                  placeholder="abc123"
                  className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2.5 py-1.5 text-xs font-mono"
                />
              </div>
              <div className="md:col-span-3 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowAddCorr(false)}
                  className="rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-xs"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={createCorrMutation.isPending}
                  className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-1.5 text-xs font-medium disabled:opacity-50"
                >
                  {createCorrMutation.isPending ? "Creating..." : "Create & Rebuild JMX"}
                </button>
              </div>
            </form>
          )}

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 dark:bg-slate-800 text-xs uppercase text-slate-500">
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
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {correlations.map((c) => (
                  <tr
                    key={c.id}
                    onClick={() => setSelectedCorr(c)}
                    className="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/40"
                  >
                    <td className="px-4 py-2.5 font-mono text-xs font-semibold">
                      {editingCid === c.id ? (
                        <input
                          value={editVar}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => setEditVar(e.target.value)}
                          className="rounded border border-slate-300 dark:border-slate-700 px-2 py-1 text-xs w-28 bg-transparent"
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
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs">
                      {c.sample_run1} / {c.sample_run2}
                    </td>
                    <td className="px-4 py-2.5 text-xs">{(c.confidence * 100).toFixed(0)}%</td>
                    <td className="px-4 py-2.5">
                      <StatusBadge status={c.status} />
                    </td>
                    <td
                      className="px-4 py-2.5 text-right space-x-1.5 whitespace-nowrap"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {editingCid === c.id ? (
                        <button
                          type="button"
                          onClick={() =>
                            patchCorrMutation.mutate({
                              cid: c.id,
                              payload: { var_name: editVar, expression: editExpr },
                            })
                          }
                          className="rounded bg-brand-600 text-white px-2 py-1 text-xs"
                        >
                          Save
                        </button>
                      ) : (
                        <>
                          <button
                            type="button"
                            title="Approve"
                            onClick={() =>
                              patchCorrMutation.mutate({
                                cid: c.id,
                                payload: { status: "approved" },
                              })
                            }
                            className="p-1 text-emerald-600 hover:bg-emerald-50 rounded"
                          >
                            <Check className="h-4 w-4" />
                          </button>
                          <button
                            type="button"
                            title="Reject"
                            onClick={() =>
                              patchCorrMutation.mutate({
                                cid: c.id,
                                payload: { status: "rejected" },
                              })
                            }
                            className="p-1 text-red-600 hover:bg-red-50 rounded"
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
                            className="p-1 text-slate-600 hover:bg-slate-100 rounded"
                          >
                            <Edit3 className="h-4 w-4" />
                          </button>
                          <button
                            type="button"
                            title="Delete correlation"
                            aria-label={`Delete correlation ${c.var_name}`}
                            onClick={() => deleteCorrMutation.mutate(c.id)}
                            className="p-1 text-red-600 hover:bg-red-50 rounded"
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

          {selectedCorr && (
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <div className="text-sm font-semibold">
                  Response Snippet for <code>${`{${selectedCorr.var_name}}`}</code>
                </div>
                <span className="text-xs text-slate-500">{selectedCorr.reason}</span>
              </div>
              <div className="rounded-lg bg-slate-100 dark:bg-slate-950 p-3 text-xs overflow-x-auto">
                {renderHighlightedSnippet(selectedCorr)}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "parameters" && (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-semibold text-sm">User Input Variables &amp; Parameterization</h2>
                <p className="text-xs text-slate-500">
                  Define variables to replace literal inputs with <code>{"${field}"}</code> via CSV
                  Data Set Config (<code>users.csv</code>) and/or Test Plan User Defined Variables.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={paramMode}
                  onChange={(e) => setParamMode(e.target.value as "csv" | "udv")}
                  aria-label="Parameterization mode"
                  className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-1.5 text-xs"
                >
                  <option value="csv">CSV Data Set (data/users.csv)</option>
                  <option value="udv">User Defined Variables (TestPlan)</option>
                </select>
                <button
                  type="button"
                  onClick={() =>
                    setParamRows((prev) => [
                      ...prev,
                      { field: "", run1_value: "", run2_value: "", where_used: "" },
                    ])
                  }
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
                >
                  <Plus className="h-3.5 w-3.5" /> Add Variable
                </button>
                <button
                  type="button"
                  disabled={saveParamsMutation.isPending}
                  onClick={() => saveParamsMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-1.5 text-xs font-medium"
                >
                  <Save className="h-3.5 w-3.5" />
                  {saveParamsMutation.isPending ? "Saving..." : "Save & Regenerate JMX"}
                </button>
              </div>
            </div>

            <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-lg">
              <table className="w-full text-sm">
                <thead className="bg-slate-50 dark:bg-slate-800 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-3 py-2 text-left">Variable (field)</th>
                    <th className="px-3 py-2 text-left">Run 1 Value</th>
                    <th className="px-3 py-2 text-left">Run 2 Value</th>
                    <th className="px-3 py-2 text-left">Where Used</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {paramRows.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-4 text-center text-xs text-slate-500">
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
                              setParamRows((prev) =>
                                prev.map((r, i) => (i === idx ? { ...r, field: e.target.value } : r))
                              )
                            }
                            placeholder="username"
                            className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1 text-xs font-mono"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            value={row.run1_value}
                            onChange={(e) =>
                              setParamRows((prev) =>
                                prev.map((r, i) =>
                                  i === idx ? { ...r, run1_value: e.target.value } : r
                                )
                              )
                            }
                            placeholder="Run 1 value"
                            className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1 text-xs font-mono"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            value={row.run2_value}
                            onChange={(e) =>
                              setParamRows((prev) =>
                                prev.map((r, i) =>
                                  i === idx ? { ...r, run2_value: e.target.value } : r
                                )
                              )
                            }
                            placeholder="Run 2 value"
                            className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1 text-xs font-mono"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            value={row.where_used}
                            onChange={(e) =>
                              setParamRows((prev) =>
                                prev.map((r, i) =>
                                  i === idx ? { ...r, where_used: e.target.value } : r
                                )
                              )
                            }
                            placeholder="POST /login"
                            className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="p-2 text-right">
                          <button
                            type="button"
                            onClick={() =>
                              setParamRows((prev) => prev.filter((_, i) => i !== idx))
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

            {job.suggested_inputs.length > 0 && (
              <div className="rounded-lg border border-amber-200 dark:border-amber-800/60 bg-amber-50/50 dark:bg-amber-950/20 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-amber-900 dark:text-amber-200">
                    Detected Differing Inputs (Not Yet Parameterized)
                  </div>
                  <button
                    type="button"
                    disabled={saveParamsMutation.isPending}
                    onClick={() => {
                      const merged = [...paramRows];
                      for (const sug of job.suggested_inputs) {
                        if (
                          !merged.some(
                            (p) => p.field === sug.field && p.run1_value === sug.run1_value
                          )
                        ) {
                          merged.push(sug);
                        }
                      }
                      setParamRows(merged);
                      api
                        .updateParameters(jobId, { user_inputs: merged, param_mode: paramMode })
                        .then(() => {
                          refresh();
                          pushToast(
                            "success",
                            "Parameterized all detected inputs and regenerated JMX."
                          );
                        })
                        .catch((err: Error) => pushToast("error", err.message));
                    }}
                    className="rounded-lg bg-amber-600 hover:bg-amber-700 text-white px-3 py-1 text-xs font-medium"
                  >
                    Parameterize All &amp; Regenerate JMX
                  </button>
                </div>
                <div className="flex flex-wrap gap-2">
                  {job.suggested_inputs.map((sug, idx) => {
                    const alreadyAdded = paramRows.some(
                      (p) => p.field === sug.field && p.run1_value === sug.run1_value
                    );
                    return (
                      <button
                        key={`${sug.field}_${idx}`}
                        type="button"
                        disabled={alreadyAdded}
                        onClick={() => setParamRows((prev) => [...prev, sug])}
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

          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
            <div className="px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 text-xs font-semibold uppercase text-slate-500">
              Active Parameterized Variables in JMX ({job.parameters.length})
            </div>
            <table className="w-full text-sm">
              <thead className="bg-slate-50 dark:bg-slate-800 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 text-left">Variable</th>
                  <th className="px-4 py-3 text-left">Run 1</th>
                  <th className="px-4 py-3 text-left">Run 2</th>
                  <th className="px-4 py-3 text-left">Used In Requests</th>
                  <th className="px-4 py-3 text-left">Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {job.parameters.map((p) => (
                  <tr key={p.id}>
                    <td className="px-4 py-2.5 font-mono text-xs font-semibold">${`{${p.field}}`}</td>
                    <td className="px-4 py-2.5 font-mono text-xs">{p.run1_value}</td>
                    <td className="px-4 py-2.5 font-mono text-xs">{p.run2_value}</td>
                    <td className="px-4 py-2.5 text-xs">{p.used_in_requests.join(", ")}</td>
                    <td className="px-4 py-2.5 text-xs text-slate-500">{p.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {job.users_csv_preview && (
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
              <div className="text-xs font-semibold uppercase text-slate-500 mb-2">
                users.csv Preview
              </div>
              <pre className="text-xs font-mono bg-slate-100 dark:bg-slate-950 p-3 rounded-lg">
                {job.users_csv_preview}
              </pre>
            </div>
          )}
        </div>
      )}

      {tab === "transactions" && (
        <div className="space-y-4">
          {job.has_recorded_jmx && (
            <div className="rounded-xl border border-emerald-200 dark:border-emerald-800 bg-emerald-50/50 dark:bg-emerald-950/20 px-4 py-2.5 text-xs text-emerald-900 dark:text-emerald-200">
              Mapped Transaction Controllers from your uploaded non-correlated JMX
              {typeof job.recorded_jmx_matched === "number" &&
              typeof job.recorded_jmx_samplers_total === "number"
                ? ` (${job.recorded_jmx_matched} kept requests matched across ${job.recorded_jmx_samplers_total} recorded samplers)`
                : ""}
              .
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (!newTxName.trim()) return;
              createTxMutation.mutate(newTxName.trim());
            }}
            className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 flex flex-wrap items-center gap-2"
          >
            <input
              type="text"
              value={newTxName}
              onChange={(e) => setNewTxName(e.target.value)}
              placeholder="New transaction name (e.g. T03_Checkout)"
              className="flex-1 min-w-[200px] rounded border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-1.5 text-xs"
            />
            <button
              type="submit"
              disabled={createTxMutation.isPending}
              className="inline-flex items-center gap-1 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" /> New Transaction
            </button>
          </form>

          {job.transactions.map((tx) => (
            <div
              key={tx.id}
              className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <input
                    value={txRename[tx.id] ?? tx.name}
                    onChange={(e) =>
                      setTxRename((prev) => ({ ...prev, [tx.id]: e.target.value }))
                    }
                    className="rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2.5 py-1 text-sm font-semibold"
                  />
                  <button
                    type="button"
                    onClick={() =>
                      renameTxMutation.mutate({
                        txId: tx.id,
                        name: txRename[tx.id] ?? tx.name,
                      })
                    }
                    className="rounded-lg border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs hover:bg-slate-50 dark:hover:bg-slate-800"
                  >
                    Rename
                  </button>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs text-slate-500">
                    {tx.request_indices.length} samplers
                  </span>
                  {(job.transactions.length > 1 || tx.request_indices.length === 0) && (
                    <button
                      type="button"
                      aria-label={`Delete transaction ${tx.name}`}
                      onClick={() => deleteTxMutation.mutate(tx.id)}
                      className="text-red-500 hover:text-red-700 p-1 rounded hover:bg-red-50 dark:hover:bg-red-950/30"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>

              <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                {tx.request_indices.map((reqIdx) => (
                  <li key={reqIdx} className="py-2 flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-xs">
                      [{reqIdx}] {tx.sampler_names[reqIdx] || `Request ${reqIdx}`}
                    </span>
                    {job.transactions.length > 1 && (
                      <div className="flex items-center gap-1.5">
                        <select
                          value={moveTargets[reqIdx] || tx.id}
                          onChange={(e) =>
                            setMoveTargets((prev) => ({ ...prev, [reqIdx]: e.target.value }))
                          }
                          className="rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1 text-xs"
                        >
                          {job.transactions.map((opt) => (
                            <option key={opt.id} value={opt.id}>
                              {opt.name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() =>
                            moveMutation.mutate({
                              reqIdx,
                              targetTxId: moveTargets[reqIdx] || tx.id,
                            })
                          }
                          className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2 py-1 text-xs hover:bg-slate-50 dark:hover:bg-slate-800"
                        >
                          <ArrowRightLeft className="h-3 w-3" /> Move
                        </button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}

      {tab === "review" && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          {reviewItems.length === 0 ? (
            <div className="p-6 text-sm text-slate-500">
              No unresolved or client-generated items require review.
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-slate-50 dark:bg-slate-800 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 text-left">Variable</th>
                  <th className="px-4 py-3 text-left">Type</th>
                  <th className="px-4 py-3 text-left">Suggested JMeter Function</th>
                  <th className="px-4 py-3 text-left">Reason</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {reviewItems.map((item) => (
                  <tr key={item.id}>
                    <td className="px-4 py-2.5 font-mono text-xs">{item.var_name}</td>
                    <td className="px-4 py-2.5 text-xs">{item.correlation_type}</td>
                    <td className="px-4 py-2.5 font-mono text-xs">
                      {item.suggested_function || "-"}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-slate-500">{item.reason}</td>
                    <td className="px-4 py-2.5 text-right space-x-2 whitespace-nowrap">
                      {item.correlation_type === "unknown" && (
                        <button
                          type="button"
                          onClick={() => promoteMutation.mutate(item.id)}
                          className="text-xs font-medium text-brand-600 hover:underline"
                        >
                          Make Parameter
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() =>
                          patchCorrMutation.mutate({
                            cid: item.id,
                            payload: { status: "approved" },
                          })
                        }
                        className="text-xs text-emerald-600 hover:underline"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          patchCorrMutation.mutate({
                            cid: item.id,
                            payload: { status: "rejected" },
                          })
                        }
                        className="text-xs text-red-600 hover:underline"
                      >
                        Reject
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {tab === "downloads" && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {[
            {
              file: "bundle.zip",
              desc: "Full project folder: enhanced script/ (final.jmx + data/users.csv) & log/ (run1.xml, run2.xml)",
            },
            { file: "final.jmx", desc: "enhanced script/final.jmx (STR01, T01_*, DC_*, DP_*)" },
            ...(job.param_mode !== "udv"
              ? [{ file: "users.csv", desc: "enhanced script/data/users.csv (CSV Data Set)" }]
              : []),
            { file: "report.html", desc: "Offline HTML correlation, filter & alignment report" },
            { file: "report.csv", desc: "Machine-readable correlation & parameter summary" },
          ].map((item) => (
            <a
              key={item.file}
              href={`/api/jobs/${job.id}/download/${item.file}`}
              download={item.file}
              className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 hover:border-brand-500 transition flex items-start justify-between gap-3 shadow-sm"
            >
              <div>
                <div className="font-mono text-sm font-semibold">{item.file}</div>
                <div className="text-xs text-slate-500 mt-1">{item.desc}</div>
              </div>
              <Download className="h-5 w-5 text-brand-600 shrink-0" />
            </a>
          ))}
        </div>
      )}
    </div>
  );
}
