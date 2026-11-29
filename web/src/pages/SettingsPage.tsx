import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Save, AlertTriangle, Copy } from "lucide-react";
import { api } from "../api/client";
import { useToast } from "../components/Toast";

export function SettingsPage() {
  const queryClient = useQueryClient();
  const { pushToast } = useToast();
  const [yamlText, setYamlText] = useState("");
  const [confirmPurge, setConfirmPurge] = useState(false);

  const { data } = useQuery({
    queryKey: ["default-settings"],
    queryFn: api.getDefaultSettings,
  });

  useEffect(() => {
    if (data?.yaml_text) {
      setYamlText(data.yaml_text);
    }
  }, [data]);

  const saveMutation = useMutation({
    mutationFn: () => api.updateDefaultSettings(yamlText),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["default-settings"] });
      pushToast("success", "Default YAML configuration saved.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const purgeMutation = useMutation({
    mutationFn: api.purgeAllData,
    onSuccess: () => {
      queryClient.invalidateQueries();
      setConfirmPurge(false);
      pushToast("success", "All projects, jobs, and uploaded JTL files deleted.");
    },
    onError: (e: Error) => pushToast("error", e.message),
  });

  const lineCount = yamlText ? yamlText.split("\n").length : 0;

  return (
    <div className="space-y-8 max-w-4xl">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Settings
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
          Edit default YAML rules, sensitive-value masking, and local workspace retention.
        </p>
      </div>

      <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] overflow-hidden shadow-card">
        <div className="px-6 py-4 border-b border-slate-200/80 dark:border-white/[0.06] flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold text-sm">Default Configuration (YAML)</h2>
            <p className="text-xs text-slate-500 tabular-nums mt-0.5">{lineCount} lines</p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                navigator.clipboard.writeText(yamlText);
                pushToast("info", "Copied YAML configuration.");
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-white/[0.1] px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <Copy className="h-3.5 w-3.5" /> Copy
            </button>
            <button
              type="button"
              onClick={() => saveMutation.mutate()}
              disabled={saveMutation.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-4 py-1.5 text-xs font-medium shadow-sm transition-colors"
            >
              <Save className="h-3.5 w-3.5" /> Save Config
            </button>
          </div>
        </div>
        <div className="p-4 bg-slate-50/50 dark:bg-slate-950/60">
          <textarea
            rows={18}
            value={yamlText}
            onChange={(e) => setYamlText(e.target.value)}
            aria-label="Default YAML Configuration"
            spellCheck={false}
            className="w-full rounded-lg border border-slate-200 dark:border-white/[0.08] bg-white dark:bg-[#090d16] p-3.5 font-mono text-xs leading-relaxed focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
        </div>
      </div>

      <div className="rounded-xl border border-red-200 dark:border-red-900/60 bg-red-50/50 dark:bg-red-950/20 p-6 space-y-3">
        <div className="flex items-center gap-2 text-red-700 dark:text-red-300 font-semibold text-sm">
          <AlertTriangle className="h-4 w-4" />
          Danger Zone — Storage &amp; Privacy
        </div>
        <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
          Permanently remove all projects, SQLite job records, uploaded JTLs, and generated JMX
          artifacts from local storage.
        </p>
        {!confirmPurge ? (
          <button
            type="button"
            onClick={() => setConfirmPurge(true)}
            className="rounded-lg border border-red-300 dark:border-red-800 bg-white dark:bg-transparent text-red-700 dark:text-red-300 px-4 py-2 text-xs font-semibold hover:bg-red-50 dark:hover:bg-red-950/40 transition-colors"
          >
            Delete All Data
          </button>
        ) : (
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => purgeMutation.mutate()}
              className="rounded-lg bg-red-600 hover:bg-red-700 text-white px-4 py-2 text-xs font-semibold shadow-sm"
            >
              Confirm Permanent Delete
            </button>
            <button
              type="button"
              onClick={() => setConfirmPurge(false)}
              className="text-xs text-slate-600 dark:text-slate-300 hover:underline"
            >
              Cancel
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
