import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { FolderPlus, ArrowRight, FileCode2, Clock, Edit3, Trash2, Check, X } from "lucide-react";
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
          <h1 className="text-2xl font-bold tracking-tight">Projects Dashboard</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Compare two JMeter XML JTL runs to generate correlated, parameterized JMX test plans.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowCreate((v) => !v)}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-4 py-2 text-sm font-medium hover:bg-slate-50 dark:hover:bg-slate-800 transition"
        >
          <FolderPlus className="h-4 w-4 text-brand-600" />
          New Project
        </button>
      </div>

      {showCreate && (
        <form
          onSubmit={handleCreate}
          className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-wrap gap-3 items-center shadow-sm"
        >
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="e.g. Checkout Flow v2"
            aria-label="Project name"
            className="flex-1 min-w-[220px] rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
          <button
            type="submit"
            disabled={createMutation.isPending}
            className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-4 py-2 text-sm font-medium disabled:opacity-50"
          >
            {createMutation.isPending ? "Creating..." : "Create Project"}
          </button>
        </form>
      )}

      <section>
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-500 mb-3">
          Projects
        </h2>
        {loadingProjects ? (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="h-28 rounded-xl bg-slate-200 dark:bg-slate-800 animate-pulse"
              />
            ))}
          </div>
        ) : projects.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 p-8 text-center">
            <FileCode2 className="h-8 w-8 mx-auto text-slate-400 mb-2" />
            <p className="text-sm font-medium">No projects yet</p>
            <p className="text-xs text-slate-500 mt-1 mb-4">
              Create your first project to upload Run 1 &amp; Run 2 JTL XML files.
            </p>
            <button
              type="button"
              onClick={() => setShowCreate(true)}
              className="rounded-lg bg-brand-600 text-white px-4 py-2 text-sm font-medium"
            >
              Create First Project
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {projects.map((p) => (
              <div
                key={p.id}
                onClick={() => onSelectProject(p.id)}
                className={`cursor-pointer rounded-xl border p-4 bg-white dark:bg-slate-900 transition shadow-sm ${
                  p.id === selectedProjectId
                    ? "border-brand-500 ring-2 ring-brand-500/20"
                    : "border-slate-200 dark:border-slate-800 hover:border-slate-300"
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
                        className="w-full rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1 text-sm font-semibold"
                      />
                      <button
                        type="button"
                        aria-label="Save project name"
                        onClick={() => {
                          if (editName.trim()) {
                            renameMutation.mutate({ id: p.id, name: editName.trim() });
                          }
                        }}
                        className="p-1 text-emerald-600 hover:bg-emerald-50 rounded"
                      >
                        <Check className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        aria-label="Cancel rename"
                        onClick={() => setEditingId(null)}
                        className="p-1 text-slate-500 hover:bg-slate-100 rounded"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>
                  ) : (
                    <div className="font-semibold text-base truncate">{p.name}</div>
                  )}
                  <span className="text-xs rounded-md bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-slate-600 dark:text-slate-300 shrink-0">
                    {p.job_count} jobs
                  </span>
                </div>
                <div className="mt-2 text-xs text-slate-500 flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" />
                  {new Date(p.created_at).toLocaleString()}
                </div>
                <div className="mt-4 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                    <button
                      type="button"
                      aria-label={`Rename project ${p.name}`}
                      onClick={() => {
                        setEditingId(p.id);
                        setEditName(p.name);
                        setConfirmDeleteId(null);
                      }}
                      className="p-1.5 text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 rounded hover:bg-slate-100 dark:hover:bg-slate-800"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                    </button>
                    {confirmDeleteId === p.id ? (
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => deleteProjectMutation.mutate(p.id)}
                          disabled={deleteProjectMutation.isPending}
                          className="rounded bg-red-600 hover:bg-red-700 text-white px-2 py-0.5 text-xs font-medium"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded border border-slate-300 dark:border-slate-700 px-2 py-0.5 text-xs"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        aria-label={`Delete project ${p.name}`}
                        onClick={() => setConfirmDeleteId(p.id)}
                        className="p-1.5 text-red-500 hover:text-red-700 rounded hover:bg-red-50 dark:hover:bg-red-950/30"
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
                    className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:text-brand-700"
                  >
                    New Job <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section>
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-500 mb-3">
          Recent Jobs
        </h2>
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden shadow-sm">
          {loadingJobs ? (
            <div className="p-6 text-sm text-slate-500">Loading jobs...</div>
          ) : jobs.length === 0 ? (
            <div className="p-6 text-sm text-slate-500">
              No correlation jobs run yet. Click <strong>New Job</strong> to start.
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-slate-50 dark:bg-slate-800/60 text-left text-xs uppercase text-slate-500">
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
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {jobs.slice(0, 10).map((j) => (
                  <tr key={j.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3 font-mono text-xs">{j.id}</td>
                    <td className="px-4 py-3">{j.project_name || j.project_id}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={j.mode} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={j.status} />
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600 dark:text-slate-300">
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
                        className="text-brand-600 hover:underline font-medium text-xs"
                      >
                        Open
                      </Link>
                      <button
                        type="button"
                        aria-label={`Delete job ${j.id}`}
                        onClick={() => deleteJobMutation.mutate(j.id)}
                        className="text-red-600 hover:text-red-700 inline-flex items-center align-middle"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  );
}
