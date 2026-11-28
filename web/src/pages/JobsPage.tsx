import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Trash2 } from "lucide-react";
import { api } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/Toast";

export function JobsPage({ selectedProjectId }: { selectedProjectId: string }) {
  const queryClient = useQueryClient();
  const { pushToast } = useToast();

  const { data: jobs = [], isLoading } = useQuery({
    queryKey: ["jobs", selectedProjectId],
    queryFn: () => api.listJobs(selectedProjectId || undefined),
  });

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
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Jobs</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            All correlation jobs {selectedProjectId ? "for the selected project" : "across projects"}.
          </p>
        </div>
        <Link
          to="/jobs/new"
          className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-4 py-2 text-sm font-medium"
        >
          Start New Job
        </Link>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden shadow-sm">
        {isLoading ? (
          <div className="p-6 text-sm text-slate-500">Loading jobs...</div>
        ) : jobs.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">No jobs found.</div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-slate-50 dark:bg-slate-800/60 text-left text-xs uppercase text-slate-500">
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
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {jobs.map((j) => (
                <tr key={j.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td className="px-4 py-3 font-mono text-xs">{j.id}</td>
                  <td className="px-4 py-3">{j.project_name}</td>
                  <td className="px-4 py-3">
                    <StatusBadge status={j.mode} />
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={j.status} />
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">{j.stage || "-"}</td>
                  <td className="px-4 py-3 text-xs">
                    {j.summary
                      ? `${j.summary.requests_kept} reqs, ${j.summary.correlations_approved} corr, ${j.summary.transactions_count} tx`
                      : "-"}
                  </td>
                  <td className="px-4 py-3 text-right space-x-3">
                    <Link
                      to={`/jobs/${j.id}`}
                      className="text-brand-600 hover:underline text-xs font-medium"
                    >
                      Inspect
                    </Link>
                    <button
                      type="button"
                      onClick={() => delMutation.mutate(j.id)}
                      aria-label={`Delete job ${j.id}`}
                      className="text-red-600 hover:text-red-700 inline-flex items-center"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
