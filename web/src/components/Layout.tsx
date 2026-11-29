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
  FilePlus2,
  Menu,
  X,
} from "lucide-react";
import { api } from "../api/client";

interface LayoutProps {
  selectedProjectId: string;
  onSelectProject: (id: string) => void;
  children: React.ReactNode;
}

export function Layout({ selectedProjectId, onSelectProject, children }: LayoutProps) {
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);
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
    `group flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] font-medium transition-colors ${
      isActive
        ? "bg-brand-50 text-brand-700 ring-1 ring-inset ring-brand-500/20 dark:bg-brand-500/15 dark:text-brand-200 dark:ring-brand-400/20"
        : "text-slate-600 hover:bg-slate-100/80 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-white/[0.04] dark:hover:text-slate-100"
    }`;

  const sidebarContent = (
    <>
      <div className="h-14 px-4 flex items-center justify-between border-b border-slate-200/80 dark:border-white/[0.06]">
        <div className="flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-lg bg-gradient-to-br from-brand-500 to-brand-700 text-white flex items-center justify-center shadow-sm">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight leading-none">CorrelateIQ</div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">
              JTL → JMX Studio
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="lg:hidden p-1 text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
          aria-label="Close navigation"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="p-3 flex-1 flex flex-col gap-5 overflow-y-auto">
        <div>
          <div className="px-3 mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
            Workspace
          </div>
          <nav className="space-y-1" aria-label="Sidebar navigation">
            <NavLink to="/" end className={navClass} onClick={() => setMobileOpen(false)}>
              <FolderKanban className="h-4 w-4 shrink-0" />
              Projects
            </NavLink>
            <NavLink to="/jobs" className={navClass} onClick={() => setMobileOpen(false)}>
              <ListChecks className="h-4 w-4 shrink-0" />
              Jobs
            </NavLink>
            <NavLink to="/jobs/new" className={navClass} onClick={() => setMobileOpen(false)}>
              <FilePlus2 className="h-4 w-4 shrink-0" />
              Correlation Wizard
            </NavLink>
            <NavLink to="/settings" className={navClass} onClick={() => setMobileOpen(false)}>
              <Settings className="h-4 w-4 shrink-0" />
              Settings
            </NavLink>
          </nav>
        </div>
      </div>

      <div className="p-3 border-t border-slate-200/80 dark:border-white/[0.06]">
        <div className="rounded-lg bg-emerald-50/70 dark:bg-emerald-500/10 border border-emerald-200/70 dark:border-emerald-500/20 px-3 py-2 text-[11px] font-medium text-emerald-800 dark:text-emerald-300 flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
          <span>100% Offline &amp; Deterministic</span>
        </div>
      </div>
    </>
  );

  return (
    <div className="min-h-screen flex bg-slate-50 dark:bg-[#090d16]">
      {/* Desktop sidebar */}
      <aside className="hidden lg:flex w-64 shrink-0 border-r border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#0d121f] flex-col">
        {sidebarContent}
      </aside>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/50"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative w-64 max-w-[80vw] bg-white dark:bg-[#0d121f] border-r border-slate-200 dark:border-white/[0.08] flex flex-col z-10">
            {sidebarContent}
          </aside>
        </div>
      )}

      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-20 h-14 px-4 sm:px-6 border-b border-slate-200/80 dark:border-white/[0.06] bg-white/95 dark:bg-[#0d121f]/95 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
              className="lg:hidden rounded-lg border border-slate-200 dark:border-slate-700 p-1.5 text-slate-600 dark:text-slate-300"
            >
              <Menu className="h-4 w-4" />
            </button>
            <label
              htmlFor="project-switcher"
              className="hidden sm:inline text-xs font-medium text-slate-500 dark:text-slate-400"
            >
              Workspace
            </label>
            <select
              id="project-switcher"
              value={selectedProjectId}
              onChange={(e) => onSelectProject(e.target.value)}
              className="max-w-[220px] sm:max-w-xs truncate rounded-lg border border-slate-200 dark:border-white/[0.1] bg-slate-50 dark:bg-slate-900 px-3 py-1.5 text-[13px] font-medium focus:outline-none focus:ring-2 focus:ring-brand-500"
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

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => navigate("/jobs/new")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3.5 py-1.5 text-[13px] font-medium shadow-sm transition-colors"
            >
              <Plus className="h-4 w-4" />
              <span>New Job</span>
            </button>
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              aria-label="Toggle theme"
              className="rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 p-2 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
            >
              {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
