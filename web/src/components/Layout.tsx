import React, { useEffect, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  FolderKanban,
  ListChecks,
  Settings,
  Plus,
  Moon,
  Sun,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { api } from "../api/client";

interface LayoutProps {
  selectedProjectId: string;
  onSelectProject: (id: string) => void;
  children: React.ReactNode;
}

export function Layout({ selectedProjectId, onSelectProject, children }: LayoutProps) {
  const navigate = useNavigate();
  const [dark, setDark] = useState<boolean>(() => {
    return localStorage.getItem("correlateiq-theme") === "dark";
  });

  useEffect(() => {
    const root = document.documentElement;
    if (dark) {
      root.classList.add("dark");
      localStorage.setItem("correlateiq-theme", "dark");
    } else {
      root.classList.remove("dark");
      localStorage.setItem("correlateiq-theme", "light");
    }
  }, [dark]);

  const { data: projects = [] } = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects,
  });

  useEffect(() => {
    if (projects.length === 0) {
      if (selectedProjectId) {
        onSelectProject("");
      }
      return;
    }
    if (!selectedProjectId || !projects.some((p) => p.id === selectedProjectId)) {
      onSelectProject(projects[0].id);
    }
  }, [projects, selectedProjectId, onSelectProject]);

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition ${
      isActive
        ? "bg-brand-50 text-brand-700 dark:bg-brand-600/20 dark:text-brand-100"
        : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
    }`;

  return (
    <div className="min-h-screen flex bg-slate-50 dark:bg-slate-950">
      <aside className="w-60 shrink-0 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex flex-col">
        <div className="h-14 px-4 flex items-center gap-2 border-b border-slate-200 dark:border-slate-800">
          <div className="h-8 w-8 rounded-lg bg-brand-600 text-white flex items-center justify-center">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight">CorrelateIQ</div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400">JTL → JMX Studio</div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1" aria-label="Sidebar navigation">
          <NavLink to="/" end className={navClass}>
            <FolderKanban className="h-4 w-4" />
            Projects
          </NavLink>
          <NavLink to="/jobs" className={navClass}>
            <ListChecks className="h-4 w-4" />
            Jobs
          </NavLink>
          <NavLink to="/settings" className={navClass}>
            <Settings className="h-4 w-4" />
            Settings
          </NavLink>
        </nav>

        <div className="p-3 border-t border-slate-200 dark:border-slate-800 text-xs text-slate-500 dark:text-slate-400 flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0" />
          <span>100% Offline &amp; Deterministic</span>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 px-6 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <label htmlFor="project-switcher" className="text-xs font-medium text-slate-500">
              Project
            </label>
            <select
              id="project-switcher"
              value={selectedProjectId}
              onChange={(e) => onSelectProject(e.target.value)}
              className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
            >
              {projects.length === 0 ? (
                <option value="">No projects yet</option>
              ) : (
                projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.job_count})
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => navigate("/jobs/new")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-1.5 text-sm font-medium shadow-sm transition"
            >
              <Plus className="h-4 w-4" />
              New Job
            </button>
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              aria-label="Toggle theme"
              className="rounded-lg border border-slate-200 dark:border-slate-700 p-2 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </header>

        <main className="flex-1 p-6 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
