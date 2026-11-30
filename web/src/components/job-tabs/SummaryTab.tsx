import { memo } from "react";
import { ArrowRight, CheckCircle2, AlertTriangle, Globe, Layers } from "lucide-react";
import type { JobSummary } from "../../types";

interface SummaryTabProps {
  summary: JobSummary;
  onJumpTab: (tab: "review" | "downloads" | "correlations" | "parameters") => void;
}

export const SummaryTab = memo(function SummaryTab({ summary, onJumpTab }: SummaryTabProps) {
  const confPct = Math.round(summary.alignment_confidence * 100);
  const hostText = summary.default_host
    ? `${summary.default_protocol || "http"}://${summary.default_host}${
        summary.default_port ? `:${summary.default_port}` : ""
      }`
    : "Mixed";

  const cards = [
    { label: "Requests Kept", val: `${summary.requests_kept} / ${summary.requests_total}` },
    { label: "Static / 3rd-Party Filtered", val: String(summary.requests_filtered) },
    {
      label: "Approved Correlations",
      val: `${summary.correlations_approved} / ${summary.correlations_total}`,
    },
    { label: "Parameters (users.csv)", val: String(summary.parameters_count) },
    { label: "Transactions", val: String(summary.transactions_count) },
    { label: "Needs Review", val: String(summary.needs_review_count) },
    { label: "Alignment Confidence", val: `${confPct}%` },
    { label: "Default Host", val: hostText },
  ];

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {cards.map((card) => (
          <div
            key={card.label}
            className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-4 shadow-card"
          >
            <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
              {card.label}
            </div>
            <div className="text-xl font-bold tracking-tight tabular-nums mt-1.5 truncate">
              {card.val}
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-5 shadow-card space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <Globe className="h-4 w-4 text-brand-500" />
              Run Alignment Health
            </div>
            <span className="text-sm font-bold tabular-nums">{confPct}%</span>
          </div>
          <div className="h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${
                confPct >= 80 ? "bg-emerald-500" : "bg-amber-500"
              }`}
              style={{ width: `${confPct}%` }}
            />
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Target host: <span className="font-mono">{hostText}</span>
          </p>
        </div>

        <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-5 shadow-card flex flex-col justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-semibold">
            {summary.needs_review_count > 0 ? (
              <AlertTriangle className="h-4 w-4 text-amber-500" />
            ) : (
              <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            )}
            Next Recommended Action
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            {summary.needs_review_count > 0
              ? `${summary.needs_review_count} dynamic/unknown item(s) need review or promotion to dp_* parameters.`
              : "All dynamic correlations are validated. Your final.jmx & bundle.zip are ready to download."}
          </p>
          <div className="flex flex-wrap gap-2">
            {summary.needs_review_count > 0 ? (
              <button
                type="button"
                onClick={() => onJumpTab("review")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white px-3 py-1.5 text-xs font-medium"
              >
                Inspect Review Items <ArrowRight className="h-3.5 w-3.5" />
              </button>
            ) : (
              <button
                type="button"
                onClick={() => onJumpTab("downloads")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-3 py-1.5 text-xs font-medium"
              >
                Open Downloads <ArrowRight className="h-3.5 w-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={() => onJumpTab("correlations")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-white/[0.1] px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              <Layers className="h-3.5 w-3.5" /> Correlations ({summary.correlations_total})
            </button>
          </div>
        </div>
      </div>
    </div>
  );
});
