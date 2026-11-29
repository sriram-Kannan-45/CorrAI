import { useDeferredValue, useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Search, Trash2, ArrowUpRight } from "lucide-react";
import { api } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/Toast";

const STATUS_FILTERS = ["all", "done", "review", "running", "failed"] as const;

export function JobsPage({ selectedProjectId }: { selectedProjectId: string }) {
  const queryClient = useQueryClient();
  const { pushToast } = useToast();
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [statusFilter, setStatusFilter] = useState<(typeof STATUS_FILTERS)[number]>("all");

  const { data: jobs = [], isLoading } = useQuery({
    queryKey: ["jobs", selectedProjectId],
    queryFn: () => api.listJobs(selectedProjectId || undefined),
  });

  const filteredJobs = useMemo(() => {
    const q = deferredSearch.trim().toLowerCase();
    return jobs.filter((j) => {
      if (statusFilter !== "all" && j.status !== statusFilter) return false;
      if (!q) return true;
      return (
        j.id.toLowerCase().includes(q) ||
        j.project_name.toLowerCase().includes(q) ||
        j.status.toLowerCase().includes(q) ||
        (j.stage || "").toLowerCase().includes(q)
      );
    });
  }, [jobs, deferredSearch, statusFilter]);

  const delMutation = useMutation({
    mutationFn: api.deleteJob,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      pushToast("success", "Job and all stored artifacts deleted.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">Jobs</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
            Correlation history {selectedProjectId ? "for the selected project" : "across all projects"}.
          </p>
        </div>
        <Link
          to="/jobs/new"
          className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-4 py-2 text-sm font-medium shadow-sm transition-colors"
        >
          Start New Job
        </Link>
      </div>

      {/* Filter Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1 rounded-lg border border-slate-200 dark:border-white/[0.08] bg-white dark:bg-[#111827] p-1">
          {STATUS_FILTERS.map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`rounded-md px-3 py-1 text-xs font-medium capitalize transition-colors ${
                statusFilter === st
                  ? "bg-brand-600 text-white shadow-sm"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
              }`}
            >
              {st}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-64">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by ID or project..."
            className="w-full rounded-lg border border-slate-200 dark:border-white/[0.08] bg-white dark:bg-[#111827] pl-9 pr-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
        </div>
      </div>

      <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
        {isLoading ? (
          <div className="p-6 text-sm text-slate-500">Loading jobs...</div>
        ) : filteredJobs.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            {jobs.length === 0 ? "No jobs found." : "No jobs match the current filter."}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 border-b border-slate-200/80 dark:border-white/[0.06]">
                <tr>
                  <th className="px-4 py-3">ID</th>
                  <th className="px-4 py-3">Project</th>
                  <th className="px-4 py-3">Mode</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Stage</th>
                  <th className="px-4 py-3">Summary</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                {filteredJobs.map((j) => (
                  <tr
                    key={j.id}
                    className="hover:bg-slate-50/70 dark:hover:bg-white/[0.02] transition-colors"
                  >
                    <td className="px-4 py-3 font-mono text-xs font-medium text-slate-700 dark:text-slate-300">
                      {j.id}
                    </td>
                    <td className="px-4 py-3 font-medium">{j.project_name}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={j.mode} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={j.status} />
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">{j.stage || "-"}</td>
                    <td className="px-4 py-3 text-xs tabular-nums text-slate-600 dark:text-slate-300">
                      {j.summary
                        ? `${j.summary.requests_kept} reqs • ${j.summary.correlations_approved} corr • ${j.summary.transactions_count} tx`
                        : "-"}
                    </td>
                    <td className="px-4 py-3 text-right space-x-3 whitespace-nowrap">
                      <Link
                        to={`/jobs/${j.id}`}
                        className="inline-flex items-center gap-1 text-brand-600 dark:text-brand-400 hover:underline text-xs font-semibold"
                      >
                        Inspect <ArrowUpRight className="h-3.5 w-3.5" />
                      </Link>
                      <button
                        type="button"
                        onClick={() => delMutation.mutate(j.id)}
                        aria-label={`Delete job ${j.id}`}
                        className="text-slate-400 hover:text-red-600 inline-flex items-center align-middle transition-colors"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
