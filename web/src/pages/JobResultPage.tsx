import { useCallback, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Download, RefreshCw, Trash2, ChevronRight } from "lucide-react";
import { api } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/Toast";
import { SummaryTab } from "../components/job-tabs/SummaryTab";
import { AlignmentTab, FilteredTab } from "../components/job-tabs/DataTabs";
import { CorrelationsTab } from "../components/job-tabs/CorrelationsTab";
import { TransactionsTab } from "../components/job-tabs/TransactionsTab";
import {
  DownloadsTab,
  ParametersTab,
  ReviewTab,
} from "../components/job-tabs/ParametersAndReviewTabs";
import type { UserInputRow } from "../types";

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
  const [paramRows, setParamRows] = useState<UserInputRow[]>([]);
  const [paramMode, setParamMode] = useState<"csv" | "udv">("csv");

  const { data: job, isLoading } = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => api.getJob(jobId),
    refetchInterval: (q) => (q.state.data?.status === "running" ? 750 : false),
  });

  useEffect(() => {
    if (!job) return;
    setParamMode(job.param_mode === "udv" ? "udv" : "csv");
    const cfgInputs = (job.config?.user_inputs as UserInputRow[] | undefined) || [];
    setParamRows(cfgInputs);
  }, [job]);

  const { data: correlations = [] } = useQuery({
    queryKey: ["correlations", jobId],
    queryFn: () => api.listCorrelations(jobId),
    enabled: Boolean(jobId),
  });

  const refresh = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ["job", jobId] });
    queryClient.invalidateQueries({ queryKey: ["correlations", jobId] });
    queryClient.invalidateQueries({ queryKey: ["jobs"] });
  }, [queryClient, jobId]);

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
    mutationFn: (payload: {
      var_name: string;
      source_request_index: number;
      extractor_type: string;
      expression: string;
      scope_target: string;
      sample_run1: string;
    }) => api.createCorrelation(jobId, payload),
    onSuccess: (created) => {
      refresh();
      pushToast("success", `Created correlation \${${created.var_name}} and rebuilt JMX.`);
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const deleteCorrMutation = useMutation({
    mutationFn: (cid: string) => api.deleteCorrelation(jobId, cid),
    onSuccess: () => {
      refresh();
      pushToast("success", "Correlation deleted and JMX regenerated.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const createTxMutation = useMutation({
    mutationFn: (name: string) => api.createTransaction(jobId, name),
    onSuccess: () => {
      refresh();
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
    mutationFn: (rows?: UserInputRow[]) =>
      api.updateParameters(jobId, { user_inputs: rows ?? paramRows, param_mode: paramMode }),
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

  const reviewItems = useMemo(
    () => correlations.filter((c) => c.status === "needs_review"),
    [correlations]
  );

  const handlePatchCorr = useCallback(
    (cid: string, payload: { status?: string; expression?: string; var_name?: string }) => {
      patchCorrMutation.mutate({ cid, payload });
    },
    [patchCorrMutation]
  );

  const handleCreateCorr = useCallback(
    (payload: {
      var_name: string;
      source_request_index: number;
      extractor_type: string;
      expression: string;
      scope_target: string;
      sample_run1: string;
    }) => {
      createCorrMutation.mutate(payload);
    },
    [createCorrMutation]
  );

  const handleDeleteCorr = useCallback(
    (cid: string) => deleteCorrMutation.mutate(cid),
    [deleteCorrMutation]
  );

  const handleRestore = useCallback(
    (idx: number) => restoreMutation.mutate(idx),
    [restoreMutation]
  );

  const handleCreateTx = useCallback(
    (name: string) => createTxMutation.mutate(name),
    [createTxMutation]
  );

  const handleRenameTx = useCallback(
    (txId: string, name: string) => renameTxMutation.mutate({ txId, name }),
    [renameTxMutation]
  );

  const handleDeleteTx = useCallback(
    (txId: string) => deleteTxMutation.mutate(txId),
    [deleteTxMutation]
  );

  const handleMoveReq = useCallback(
    (reqIdx: number, targetTxId: string) => moveMutation.mutate({ reqIdx, targetTxId }),
    [moveMutation]
  );

  const handlePatchReview = useCallback(
    (cid: string, status: "approved" | "rejected") =>
      patchCorrMutation.mutate({ cid, payload: { status } }),
    [patchCorrMutation]
  );

  const handlePromote = useCallback(
    (cid: string) => promoteMutation.mutate(cid),
    [promoteMutation]
  );

  const handleSaveParams = useCallback(() => saveParamsMutation.mutate(undefined), [saveParamsMutation]);
  const handleSaveMerged = useCallback(
    (rows: UserInputRow[]) => saveParamsMutation.mutate(rows),
    [saveParamsMutation]
  );

  if (isLoading || !job) {
    return (
      <div className="space-y-4 animate-pulse">
        <div className="h-10 w-64 rounded-lg bg-slate-200 dark:bg-slate-800" />
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-24 rounded-xl bg-slate-200 dark:bg-slate-800" />
          ))}
        </div>
      </div>
    );
  }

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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400 mb-1.5">
            <Link to="/jobs" className="hover:text-slate-900 dark:hover:text-white">
              Jobs
            </Link>
            <ChevronRight className="h-3.5 w-3.5" />
            <span className="font-mono">{job.id}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-bold tracking-tight font-mono text-slate-900 dark:text-white">
              Job {job.id}
            </h1>
            <StatusBadge status={job.status} />
            <StatusBadge status={job.mode} />
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Stage: {job.stage} • Created {new Date(job.created_at).toLocaleString()}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {job.artifacts.includes("bundle.zip") && (
            <a
              href={`/api/jobs/${job.id}/download/bundle.zip`}
              download="bundle.zip"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-[#111827] px-3.5 py-2 text-xs font-medium shadow-card hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5 text-brand-600 dark:text-brand-400" />
              Bundle (.zip)
            </a>
          )}
          <button
            type="button"
            onClick={() => regenMutation.mutate()}
            disabled={regenMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-2 text-xs font-medium shadow-sm disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${regenMutation.isPending ? "animate-spin" : ""}`} />
            Regenerate JMX
          </button>
          <button
            type="button"
            onClick={() => deleteMutation.mutate()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 dark:border-red-900/60 bg-white dark:bg-transparent text-red-600 dark:text-red-400 px-3 py-2 text-xs font-medium hover:bg-red-50 dark:hover:bg-red-950/30"
          >
            <Trash2 className="h-3.5 w-3.5" /> Delete Job
          </button>
        </div>
      </div>

      {job.error_message && (
        <div className="rounded-xl border border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950/30 p-4 text-sm text-red-900 dark:text-red-100 whitespace-pre-wrap">
          {job.error_message}
        </div>
      )}

      {/* Pill / Underline Tabs */}
      <div className="border-b border-slate-200/80 dark:border-white/[0.06] flex gap-1 overflow-x-auto">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-2.5 text-xs font-semibold border-b-2 whitespace-nowrap transition-colors ${
              tab === t.id
                ? "border-brand-600 text-brand-600 dark:border-brand-400 dark:text-brand-300"
                : "border-transparent text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "summary" && job.summary && (
        <SummaryTab summary={job.summary} onJumpTab={(target) => setTab(target)} />
      )}

      {tab === "filtered" && <FilteredTab filtered={job.filtered} onRestore={handleRestore} />}

      {tab === "alignment" && job.alignment && <AlignmentTab alignment={job.alignment} />}

      {tab === "correlations" && (
        <CorrelationsTab
          correlations={correlations}
          alignmentPairs={job.alignment?.pairs || []}
          onCreate={handleCreateCorr}
          createPending={createCorrMutation.isPending}
          onPatch={handlePatchCorr}
          onDelete={handleDeleteCorr}
        />
      )}

      {tab === "parameters" && (
        <ParametersTab
          paramMode={paramMode}
          onParamModeChange={setParamMode}
          paramRows={paramRows}
          onParamRowsChange={setParamRows}
          suggestedInputs={job.suggested_inputs}
          activeParameters={job.parameters}
          usersCsvPreview={job.users_csv_preview}
          saving={saveParamsMutation.isPending}
          onSave={handleSaveParams}
          onSaveMerged={handleSaveMerged}
        />
      )}

      {tab === "transactions" && (
        <TransactionsTab
          transactions={job.transactions}
          hasRecordedJmx={job.has_recorded_jmx}
          recordedJmxMatched={job.recorded_jmx_matched}
          recordedJmxTotal={job.recorded_jmx_samplers_total}
          onCreateTx={handleCreateTx}
          createPending={createTxMutation.isPending}
          onRenameTx={handleRenameTx}
          onDeleteTx={handleDeleteTx}
          onMoveRequest={handleMoveReq}
        />
      )}

      {tab === "review" && (
        <ReviewTab
          reviewItems={reviewItems}
          onPromote={handlePromote}
          onPatchStatus={handlePatchReview}
        />
      )}

      {tab === "downloads" && <DownloadsTab jobId={job.id} paramMode={job.param_mode} />}
    </div>
  );
}
