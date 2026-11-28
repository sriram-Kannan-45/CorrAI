import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Save, AlertTriangle } from "lucide-react";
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

  return (
    <div className="space-y-8 max-w-4xl">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Edit default YAML rules, sensitive-value masking, and local workspace retention.
        </p>
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-4 shadow-sm">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">Default Configuration (YAML)</h2>
          <button
            type="button"
            onClick={() => saveMutation.mutate()}
            disabled={saveMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-4 py-2 text-sm font-medium"
          >
            <Save className="h-4 w-4" /> Save Config
          </button>
        </div>
        <textarea
          rows={18}
          value={yamlText}
          onChange={(e) => setYamlText(e.target.value)}
          aria-label="Default YAML Configuration"
          className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 font-mono text-xs focus:outline-none focus:ring-2 focus:ring-brand-500"
        />
      </div>

      <div className="rounded-xl border border-red-300 dark:border-red-900 bg-red-50/60 dark:bg-red-950/20 p-6 space-y-3">
        <div className="flex items-center gap-2 text-red-700 dark:text-red-300 font-semibold">
          <AlertTriangle className="h-5 w-5" />
          Danger Zone — Storage &amp; Privacy
        </div>
        <p className="text-xs text-slate-600 dark:text-slate-300">
          Permanently remove all projects, SQLite job records, uploaded JTLs, and generated JMX
          artifacts from local storage.
        </p>
        {!confirmPurge ? (
          <button
            type="button"
            onClick={() => setConfirmPurge(true)}
            className="rounded-lg border border-red-400 text-red-700 dark:text-red-300 px-4 py-2 text-sm font-medium hover:bg-red-100 dark:hover:bg-red-950/40"
          >
            Delete All Data
          </button>
        ) : (
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => purgeMutation.mutate()}
              className="rounded-lg bg-red-600 hover:bg-red-700 text-white px-4 py-2 text-sm font-medium"
            >
              Confirm Permanent Delete
            </button>
            <button
              type="button"
              onClick={() => setConfirmPurge(false)}
              className="text-sm text-slate-600 hover:underline"
            >
              Cancel
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
