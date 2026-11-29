import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import {
  FolderPlus,
  ArrowRight,
  FileCode2,
  Clock,
  Edit3,
  Trash2,
  Check,
  X,
  FolderKanban,
  Activity,
  Sparkles,
  SlidersHorizontal,
} from "lucide-react";
import { api } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useToast } from "../components/Toast";

interface DashboardPageProps {
  selectedProjectId: string;
  onSelectProject: (id: string) => void;
}

export function DashboardPage({ selectedProjectId, onSelectProject }: DashboardPageProps) {
  const [newName, setNewName] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { pushToast } = useToast();

  const { data: projects = [], isLoading: loadingProjects } = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects,
  });

  const { data: jobs = [], isLoading: loadingJobs } = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.listJobs(),
  });

  const metrics = useMemo(() => {
    let totalCorrs = 0;
    let totalParams = 0;
    for (const j of jobs) {
      if (j.summary) {
        totalCorrs += j.summary.correlations_approved;
        totalParams += j.summary.parameters_count;
      }
    }
    return {
      projectsCount: projects.length,
      jobsCount: jobs.length,
      approvedCorrs: totalCorrs,
      totalParams,
    };
  }, [projects.length, jobs]);

  const createMutation = useMutation({
    mutationFn: (name: string) => api.createProject(name),
    onSuccess: (proj) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      onSelectProject(proj.id);
      setNewName("");
      setShowCreate(false);
      pushToast("success", `Project "${proj.name}" created.`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const renameMutation = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) => api.updateProject(id, name),
    onSuccess: (proj) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      setEditingId(null);
      pushToast("success", `Project renamed to "${proj.name}".`);
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const deleteProjectMutation = useMutation({
    mutationFn: (id: string) => api.deleteProject(id),
    onSuccess: (_res, deletedId) => {
      setConfirmDeleteId(null);
      if (selectedProjectId === deletedId) {
        onSelectProject("");
      }
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      pushToast("success", "Project and all associated jobs deleted.");
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const deleteJobMutation = useMutation({
    mutationFn: (id: string) => api.deleteJob(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      pushToast("success", "Job deleted.");
    },
    onError: (err: Error) => pushToast("error", err.message),
  });

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    createMutation.mutate(newName.trim());
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Projects Dashboard
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
            Compare two JMeter XML JTL runs to generate correlated, parameterized JMX test plans.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowCreate((v) => !v)}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 px-4 py-2 text-sm font-medium shadow-card hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
        >
          <FolderPlus className="h-4 w-4 text-brand-600 dark:text-brand-400" />
          New Project
        </button>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          {
            label: "Active Projects",
            value: metrics.projectsCount,
            icon: FolderKanban,
            tint: "bg-brand-50 text-brand-600 dark:bg-brand-500/15 dark:text-brand-300",
          },
          {
            label: "Correlation Jobs",
            value: metrics.jobsCount,
            icon: Activity,
            tint: "bg-sky-50 text-sky-600 dark:bg-sky-500/15 dark:text-sky-300",
          },
          {
            label: "Approved Correlations",
            value: metrics.approvedCorrs,
            icon: Sparkles,
            tint: "bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300",
          },
          {
            label: "Parameterized Inputs",
            value: metrics.totalParams,
            icon: SlidersHorizontal,
            tint: "bg-amber-50 text-amber-600 dark:bg-amber-500/15 dark:text-amber-300",
          },
        ].map((kpi) => {
          const Icon = kpi.icon;
          return (
            <div
              key={kpi.label}
              className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-4 shadow-card flex items-center justify-between"
            >
              <div>
                <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                  {kpi.label}
                </div>
                <div className="text-2xl font-bold tracking-tight tabular-nums mt-1">
                  {kpi.value}
                </div>
              </div>
              <div className={`h-10 w-10 rounded-xl flex items-center justify-center ${kpi.tint}`}>
                <Icon className="h-5 w-5" />
              </div>
            </div>
          );
        })}
      </div>

      {showCreate && (
        <form
          onSubmit={handleCreate}
          className="rounded-xl border border-brand-200 dark:border-brand-500/30 bg-white dark:bg-[#111827] p-4 flex flex-wrap gap-3 items-center shadow-card"
        >
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="e.g. Checkout Flow v2"
            aria-label="Project name"
            className="flex-1 min-w-[220px] rounded-lg border border-slate-200 dark:border-white/[0.1] bg-slate-50 dark:bg-slate-900 px-3.5 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
          <button
            type="submit"
            disabled={createMutation.isPending}
            className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-4 py-2 text-sm font-medium disabled:opacity-50 shadow-sm transition-colors"
          >
            {createMutation.isPending ? "Creating..." : "Create Project"}
          </button>
          <button
            type="button"
            onClick={() => setShowCreate(false)}
            className="rounded-lg border border-slate-200 dark:border-white/[0.1] px-3 py-2 text-sm text-slate-600 dark:text-slate-300"
          >
            Cancel
          </button>
        </form>
      )}

      <section>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Projects
          </h2>
          <span className="text-xs text-slate-400 tabular-nums">{projects.length} total</span>
        </div>

        {loadingProjects ? (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="h-32 rounded-xl bg-slate-200/70 dark:bg-slate-800/70 animate-pulse"
              />
            ))}
          </div>
        ) : projects.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white dark:bg-[#111827] p-10 text-center">
            <FileCode2 className="h-9 w-9 mx-auto text-slate-400 mb-2.5" />
            <p className="text-sm font-semibold">No projects yet</p>
            <p className="text-xs text-slate-500 mt-1 mb-5">
              Create your first project to upload Run 1 &amp; Run 2 JTL XML files.
            </p>
            <button
              type="button"
              onClick={() => setShowCreate(true)}
              className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-4 py-2 text-sm font-medium shadow-sm transition-colors"
            >
              Create First Project
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {projects.map((p) => {
              const selected = p.id === selectedProjectId;
              return (
                <div
                  key={p.id}
                  onClick={() => onSelectProject(p.id)}
                  className={`group relative cursor-pointer rounded-xl border p-5 bg-white dark:bg-[#111827] transition-all shadow-card hover:shadow-elevated ${
                    selected
                      ? "border-brand-500 ring-2 ring-brand-500/15 dark:border-brand-400"
                      : "border-slate-200/80 dark:border-white/[0.06] hover:border-slate-300 dark:hover:border-white/[0.14]"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    {editingId === p.id ? (
                      <div
                        className="flex items-center gap-1.5 flex-1"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          type="text"
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          aria-label={`Rename project ${p.name}`}
                          className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-2.5 py-1 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-brand-500"
                        />
                        <button
                          type="button"
                          aria-label="Save project name"
                          onClick={() => {
                            if (editName.trim()) {
                              renameMutation.mutate({ id: p.id, name: editName.trim() });
                            }
                          }}
                          className="p-1.5 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-500/10 rounded-md"
                        >
                          <Check className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          aria-label="Cancel rename"
                          onClick={() => setEditingId(null)}
                          className="p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-md"
                        >
                          <X className="h-4 w-4" />
                        </button>
                      </div>
                    ) : (
                      <div className="font-semibold text-[15px] text-slate-900 dark:text-white truncate">
                        {p.name}
                      </div>
                    )}
                    <span className="text-[11px] font-medium tabular-nums rounded-full bg-slate-100 dark:bg-white/[0.06] px-2.5 py-0.5 text-slate-600 dark:text-slate-300 shrink-0">
                      {p.job_count} jobs
                    </span>
                  </div>

                  <div className="mt-2.5 text-xs text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                    <Clock className="h-3.5 w-3.5 shrink-0" />
                    <span>{new Date(p.created_at).toLocaleString()}</span>
                  </div>

                  <div className="mt-5 pt-3 border-t border-slate-100 dark:border-white/[0.05] flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        aria-label={`Rename project ${p.name}`}
                        onClick={() => {
                          setEditingId(p.id);
                          setEditName(p.name);
                          setConfirmDeleteId(null);
                        }}
                        className="p-1.5 text-slate-400 hover:text-slate-800 dark:hover:text-slate-100 rounded-md hover:bg-slate-100 dark:hover:bg-white/[0.06] transition-colors"
                      >
                        <Edit3 className="h-3.5 w-3.5" />
                      </button>
                      {confirmDeleteId === p.id ? (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => deleteProjectMutation.mutate(p.id)}
                            disabled={deleteProjectMutation.isPending}
                            className="rounded-md bg-red-600 hover:bg-red-700 text-white px-2 py-0.5 text-xs font-medium"
                          >
                            Confirm
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded-md border border-slate-300 dark:border-slate-700 px-2 py-0.5 text-xs"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          aria-label={`Delete project ${p.name}`}
                          onClick={() => setConfirmDeleteId(p.id)}
                          className="p-1.5 text-slate-400 hover:text-red-600 rounded-md hover:bg-red-50 dark:hover:bg-red-500/10 transition-colors"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectProject(p.id);
                        navigate("/jobs/new");
                      }}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-brand-600 dark:text-brand-400 hover:text-brand-700"
                    >
                      New Job <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="cv-auto">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Recent Jobs
          </h2>
          {jobs.length > 0 && (
            <Link
              to="/jobs"
              className="text-xs font-medium text-brand-600 dark:text-brand-400 hover:underline"
            >
              View all jobs →
            </Link>
          )}
        </div>
        <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
          {loadingJobs ? (
            <div className="p-6 text-sm text-slate-500">Loading jobs...</div>
          ) : jobs.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-500">
              No correlation jobs run yet. Click <strong>New Job</strong> to start.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 border-b border-slate-200/80 dark:border-white/[0.06]">
                  <tr>
                    <th className="px-4 py-3">Job ID</th>
                    <th className="px-4 py-3">Project</th>
                    <th className="px-4 py-3">Mode</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Correlations</th>
                    <th className="px-4 py-3">Created</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                  {jobs.slice(0, 10).map((j) => (
                    <tr
                      key={j.id}
                      className="hover:bg-slate-50/70 dark:hover:bg-white/[0.02] transition-colors"
                    >
                      <td className="px-4 py-3 font-mono text-xs font-medium text-slate-700 dark:text-slate-300">
                        {j.id}
                      </td>
                      <td className="px-4 py-3 font-medium">{j.project_name || j.project_id}</td>
                      <td className="px-4 py-3">
                        <StatusBadge status={j.mode} />
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={j.status} />
                      </td>
                      <td className="px-4 py-3 text-xs tabular-nums text-slate-600 dark:text-slate-300">
                        {j.summary
                          ? `${j.summary.correlations_approved}/${j.summary.correlations_total} approved`
                          : "-"}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {new Date(j.created_at).toLocaleString()}
                      </td>
                      <td className="px-4 py-3 text-right space-x-3 whitespace-nowrap">
                        <Link
                          to={`/jobs/${j.id}`}
                          className="text-brand-600 dark:text-brand-400 hover:underline font-medium text-xs"
                        >
                          Open
                        </Link>
                        <button
                          type="button"
                          aria-label={`Delete job ${j.id}`}
                          onClick={() => deleteJobMutation.mutate(j.id)}
                          className="text-slate-400 hover:text-red-600 inline-flex items-center align-middle transition-colors"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
