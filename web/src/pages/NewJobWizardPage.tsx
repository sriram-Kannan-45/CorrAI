import React, { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  UploadCloud,
  CheckCircle2,
  XCircle,
  Copy,
  Plus,
  Trash2,
  Play,
  RotateCcw,
  FileCode,
  FileSpreadsheet,
  Filter,
} from "lucide-react";
import { api } from "../api/client";
import { useToast } from "../components/Toast";
import type { FilterPreviewResponse, Job, ReadinessReport, UserInputRow } from "../types";

const STEPS = [
  "1. Upload",
  "2. Readiness",
  "3. Inputs",
  "4. Filters & Rules",
  "5. Run",
];

const PIPELINE_STAGES = [
  "Parsing",
  "Filtering",
  "Aligning",
  "Diffing",
  "Correlating",
  "Building JMX",
];

const DEFAULT_EXTENSIONS =
  "css,js,mjs,png,jpg,jpeg,gif,svg,ico,cur,bmp,tif,tiff,woff,woff2,ttf,eot,otf,map,webp,avif,mp4,webm,mp3,wav,ogg,flv,swf,wasm,webmanifest,gz,br";
const DEFAULT_EXCLUDE_HOSTS =
  "*google-analytics.com,*googletagmanager.com,*doubleclick.net,*googlesyndication.com,*googleadservices.com,*adservice.google.com,*accounts.google.com,*clients*.google.com,*safebrowsing.googleapis.com,*update.googleapis.com,*gvt1.com,*gvt2.com,*facebook.net,*connect.facebook.net,*hotjar.com,*segment.io,*segment.com,*mixpanel.com,*amplitude.com,*newrelic.com,*nr-data.net,*sentry.io,*clarity.ms,*bat.bing.com,*prod.do.dsp.mp.microsoft.com,*events.data.microsoft.com,*edge.microsoft.com,*smartscreen.microsoft.com,*telemetry.mozilla.org,*detectportal.firefox.com,*push.services.mozilla.com,*fonts.googleapis.com,*fonts.gstatic.com,*datadoghq.com,*cloudflareinsights.com,*fullstory.com,*heapanalytics.com,*pendo.io,*intercom.io,*launchdarkly.com,*cookielaw.org,*onetrust.com,*dynatrace.com,*eum-appdynamics.com,*bugsnag.com,*rollbar.com,*omtrdc.net,*demdex.net,*2o7.net,*digicert.com,*letsencrypt.org,ocsp.*,crl.*,*ads.linkedin.com,snap.licdn.com,*doubleverify.com,*criteo.com,*taboola.com,*outbrain.com,*adsrvr.org,*appsflyer.com,*clevertap.com,*webengage.com,*moengage.com,*useinsider.com,*quantummetric.com,*go-mpulse.net,*akstat.io,*analytics.tiktok.com";
const DEFAULT_EXCLUDE_METHODS = "OPTIONS";
const DEFAULT_EXCLUDE_REGEX =
  "gs_ri=chrome-ext-ansg\n/favicon\\.ico(?:$|\\?)\n\\.map(?:$|\\?)\nfacebook\\.com/(?:tr|plugins/)(?:$|\\?|/)\nt\\.co/i/adsct";
const DEFAULT_EXCLUDE_CONTENT_TYPES =
  "image/*,font/*,video/*,audio/*,application/font-*,application/x-font-*,application/wasm,application/manifest+json,application/ocsp-response,text/cache-manifest,text/css,application/javascript,text/javascript,application/x-javascript";

export function NewJobWizardPage({
  selectedProjectId,
  onSelectProject,
}: {
  selectedProjectId: string;
  onSelectProject: (id: string) => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { pushToast } = useToast();

  const [step, setStep] = useState(0);
  const [run1File, setRun1File] = useState<File | null>(null);
  const [run2File, setRun2File] = useState<File | null>(null);
  const [recordedJmxFile, setRecordedJmxFile] = useState<File | null>(null);
  const [inputsFile, setInputsFile] = useState<File | null>(null);
  const [uploadPct, setUploadPct] = useState(0);
  const [uploading, setUploading] = useState(false);

  const [job, setJob] = useState<Job | null>(null);
  const [userInputs, setUserInputs] = useState<UserInputRow[]>([]);
  const [paramMode, setParamMode] = useState<"csv" | "udv">("csv");
  const [detectingInputs, setDetectingInputs] = useState(false);
  const [txNamesRaw, setTxNamesRaw] = useState("");
  const [appHost, setAppHost] = useState("");

  const [includeHosts, setIncludeHosts] = useState("");
  const [excludeExtensions, setExcludeExtensions] = useState(DEFAULT_EXTENSIONS);
  const [excludeHosts, setExcludeHosts] = useState(DEFAULT_EXCLUDE_HOSTS);
  const [excludeMethods, setExcludeMethods] = useState(DEFAULT_EXCLUDE_METHODS);
  const [excludeRegex, setExcludeRegex] = useState(DEFAULT_EXCLUDE_REGEX);
  const [excludeContentTypes, setExcludeContentTypes] = useState(DEFAULT_EXCLUDE_CONTENT_TYPES);
  const [thinkGapMs, setThinkGapMs] = useState(3000);
  const [minValLen, setMinValLen] = useState(6);
  const [alignThreshold, setAlignThreshold] = useState(0.8);
  const [maskSensitive, setMaskSensitive] = useState(true);
  const [detectSameValueTokens, setDetectSameValueTokens] = useState(true);

  const [filterPreview, setFilterPreview] = useState<FilterPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewTab, setPreviewTab] = useState<"hosts" | "kept" | "filtered">("hosts");

  const { data: projects = [] } = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects,
  });

  const { data: parsedSettings } = useQuery({
    queryKey: ["parsed-settings"],
    queryFn: api.getParsedSettings,
  });

  useEffect(() => {
    if (!parsedSettings?.filters) return;
    setIncludeHosts((parsedSettings.filters.include_hosts || []).join(","));
    setExcludeHosts((parsedSettings.filters.exclude_hosts || []).join(","));
    setExcludeExtensions((parsedSettings.filters.exclude_extensions || []).join(","));
    setExcludeMethods((parsedSettings.filters.exclude_methods || ["OPTIONS"]).join(","));
    setExcludeRegex((parsedSettings.filters.exclude_url_regex || []).join("\n"));
    setExcludeContentTypes((parsedSettings.filters.exclude_content_types || []).join(","));
    if (parsedSettings.grouping?.think_time_gap_ms !== undefined) {
      setThinkGapMs(parsedSettings.grouping.think_time_gap_ms);
    }
    if (parsedSettings.diff?.min_value_length !== undefined) {
      setMinValLen(parsedSettings.diff.min_value_length);
    }
    if (parsedSettings.alignment?.min_confidence !== undefined) {
      setAlignThreshold(parsedSettings.alignment.min_confidence);
    }
    if (parsedSettings.correlation?.mask_sensitive !== undefined) {
      setMaskSensitive(parsedSettings.correlation.mask_sensitive);
    }
    if (parsedSettings.correlation?.detect_same_value_tokens !== undefined) {
      setDetectSameValueTokens(parsedSettings.correlation.detect_same_value_tokens);
    }
  }, [parsedSettings]);

  useEffect(() => {
    if (step !== 4 || !job) return;
    if (job.status === "done" || job.status === "review") {
      navigate(`/jobs/${job.id}`);
      return;
    }
    if (job.status === "failed") return;

    const timer = setInterval(async () => {
      try {
        const fresh = await api.getJob(job.id);
        setJob(fresh);
        if (fresh.status === "done" || fresh.status === "review") {
          clearInterval(timer);
          queryClient.invalidateQueries({ queryKey: ["jobs"] });
          navigate(`/jobs/${fresh.id}`);
        }
      } catch {
        // ignore transient poll error
      }
    }, 600);
    return () => clearInterval(timer);
  }, [step, job, navigate, queryClient]);

  const handleUpload = async () => {
    let targetPid = selectedProjectId;
    if (!targetPid) {
      if (projects.length > 0) {
        targetPid = projects[0].id;
      } else {
        const created = await api.createProject("Default Project");
        targetPid = created.id;
        queryClient.invalidateQueries({ queryKey: ["projects"] });
      }
      onSelectProject(targetPid);
    }

    if (!run1File) {
      pushToast("error", "Please select at least Run 1 XML JTL file.");
      return;
    }

    setUploading(true);
    setUploadPct(0);
    try {
      const createdJob = await api.uploadJob(
        targetPid,
        run1File,
        run2File,
        inputsFile,
        setUploadPct,
        recordedJmxFile
      );
      setJob(createdJob);
      const initialInputs = (createdJob.config?.user_inputs as UserInputRow[]) || [];
      setUserInputs(initialInputs);
      if (createdJob.mode === "FULL" && initialInputs.length === 0) {
        api
          .suggestInputs(createdJob.id)
          .then((detected) => {
            if (detected.length > 0) {
              setUserInputs(detected);
            }
          })
          .catch(() => {});
      }
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      setStep(1);
    } catch (err) {
      pushToast("error", (err as Error).message);
    } finally {
      setUploading(false);
    }
  };

  const handleCsvTextImport = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const txt = String(reader.result || "");
      const lines = txt.split(/\r?\n/).filter((l) => l.trim());
      const rows: UserInputRow[] = [];
      for (let i = 1; i < lines.length; i++) {
        const cols = lines[i].split(",").map((c) => c.trim());
        if (cols[0]) {
          rows.push({
            field: cols[0],
            run1_value: cols[1] || "",
            run2_value: cols[2] || "",
            where_used: cols[3] || "",
          });
        }
      }
      setUserInputs(rows);
      pushToast("success", `Imported ${rows.length} input parameter rows.`);
    };
    reader.readAsText(file);
  };

  const splitCsv = (raw: string) =>
    raw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

  const refreshFilterPreview = useCallback(
    async (override?: { include_hosts?: string[]; exclude_hosts?: string[] }) => {
      if (!job || job.mode !== "FULL") return;
      setPreviewLoading(true);
      try {
        const res = await api.previewJobFilters(job.id, {
          app_host: appHost.trim() || null,
          include_hosts: override?.include_hosts ?? splitCsv(includeHosts),
          exclude_hosts: override?.exclude_hosts ?? splitCsv(excludeHosts),
          exclude_extensions: splitCsv(excludeExtensions),
          exclude_methods: splitCsv(excludeMethods),
          exclude_url_regex: excludeRegex
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
          exclude_content_types: splitCsv(excludeContentTypes),
          alignment_min_confidence: alignThreshold,
        });
        setFilterPreview(res);
      } catch (err) {
        pushToast("error", (err as Error).message);
      } finally {
        setPreviewLoading(false);
      }
    },
    [
      job,
      appHost,
      includeHosts,
      excludeHosts,
      excludeExtensions,
      excludeMethods,
      excludeRegex,
      excludeContentTypes,
      alignThreshold,
      pushToast,
    ]
  );

  useEffect(() => {
    if (step !== 3 || !job || job.mode !== "FULL") return;
    const t = setTimeout(() => {
      void refreshFilterPreview();
    }, 220);
    return () => clearTimeout(t);
  }, [step, job, refreshFilterPreview]);

  const resetDefaults = () => {
    if (parsedSettings?.filters) {
      setIncludeHosts((parsedSettings.filters.include_hosts || []).join(","));
      setExcludeHosts((parsedSettings.filters.exclude_hosts || []).join(","));
      setExcludeExtensions((parsedSettings.filters.exclude_extensions || []).join(","));
      setExcludeMethods((parsedSettings.filters.exclude_methods || ["OPTIONS"]).join(","));
      setExcludeRegex((parsedSettings.filters.exclude_url_regex || []).join("\n"));
      setExcludeContentTypes((parsedSettings.filters.exclude_content_types || []).join(","));
      setThinkGapMs(parsedSettings.grouping?.think_time_gap_ms ?? 3000);
      setMinValLen(parsedSettings.diff?.min_value_length ?? 6);
      setAlignThreshold(parsedSettings.alignment?.min_confidence ?? 0.8);
      setMaskSensitive(parsedSettings.correlation?.mask_sensitive ?? true);
      setDetectSameValueTokens(parsedSettings.correlation?.detect_same_value_tokens ?? true);
    } else {
      setIncludeHosts("");
      setExcludeExtensions(DEFAULT_EXTENSIONS);
      setExcludeHosts(DEFAULT_EXCLUDE_HOSTS);
      setExcludeMethods(DEFAULT_EXCLUDE_METHODS);
      setExcludeRegex(DEFAULT_EXCLUDE_REGEX);
      setExcludeContentTypes(DEFAULT_EXCLUDE_CONTENT_TYPES);
      setThinkGapMs(3000);
      setMinValLen(6);
      setAlignThreshold(0.8);
      setMaskSensitive(true);
      setDetectSameValueTokens(true);
    }
    pushToast("info", "Filter & rule defaults restored.");
  };

  const handleKeepOnlyHost = (host: string) => {
    setIncludeHosts(host);
    const cleanedExclude = splitCsv(excludeHosts).filter(
      (h) => h.toLowerCase() !== host.toLowerCase() && h.toLowerCase() !== `*${host.toLowerCase()}`
    );
    setExcludeHosts(cleanedExclude.join(","));
    if (!appHost.trim()) setAppHost(host);
  };

  const handleToggleExcludeHost = (host: string) => {
    const cur = splitCsv(excludeHosts);
    const exists = cur.some(
      (h) => h.toLowerCase() === host.toLowerCase() || h.toLowerCase() === `*${host.toLowerCase()}`
    );
    const nextExclude = exists
      ? cur.filter(
          (h) =>
            h.toLowerCase() !== host.toLowerCase() && h.toLowerCase() !== `*${host.toLowerCase()}`
        )
      : [...cur, host];
    setExcludeHosts(nextExclude.join(","));
    if (!exists) {
      const nextInclude = splitCsv(includeHosts).filter(
        (h) => h.toLowerCase() !== host.toLowerCase()
      );
      setIncludeHosts(nextInclude.join(","));
    }
  };

  const detectDifferingInputs = async () => {
    if (!job) return;
    setDetectingInputs(true);
    try {
      const detected = await api.suggestInputs(job.id);
      if (detected.length > 0) {
        setUserInputs(detected);
        pushToast("info", `Detected ${detected.length} candidate input field(s).`);
      } else {
        pushToast("info", "No additional differing form/query input candidates found.");
      }
    } catch (err) {
      pushToast("error", (err as Error).message);
    } finally {
      setDetectingInputs(false);
    }
  };

  const handleStartPipeline = async () => {
    if (!job) return;
    try {
      await api.saveJobConfig(job.id, {
        app_host: appHost.trim() || null,
        transaction_names: txNamesRaw
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        user_inputs: userInputs.filter((r) => r.field.trim()),
        param_mode: paramMode,
        include_hosts: splitCsv(includeHosts),
        exclude_extensions: splitCsv(excludeExtensions),
        exclude_hosts: splitCsv(excludeHosts),
        exclude_methods: splitCsv(excludeMethods),
        exclude_url_regex: excludeRegex
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        exclude_content_types: splitCsv(excludeContentTypes),
        think_time_gap_ms: thinkGapMs,
        min_value_length: minValLen,
        alignment_min_confidence: alignThreshold,
        mask_sensitive: maskSensitive,
        detect_same_value_tokens: detectSameValueTokens,
        detect_same_value_dates: detectSameValueTokens,
      });
      const started = await api.runJob(job.id);
      setJob(started);
      setStep(4);
    } catch (err) {
      pushToast("error", (err as Error).message);
    }
  };

  const copySnippet = (txt: string) => {
    navigator.clipboard.writeText(txt);
    pushToast("success", "Copied JMeter properties snippet.");
  };

  const renderReadinessCard = (title: string, rep: ReadinessReport | null) => {
    if (!rep) return null;
    const isFull = rep.mode === "FULL";
    return (
      <div
        className={`rounded-xl border p-4 ${
          isFull
            ? "border-emerald-200 bg-emerald-50/40 dark:border-emerald-800/70 dark:bg-emerald-950/20"
            : "border-red-200 bg-red-50/50 dark:border-red-800/70 dark:bg-red-950/20"
        }`}
      >
        <div className="flex items-center justify-between mb-2">
          <div className="flex items-center gap-2 font-semibold text-sm">
            {isFull ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            ) : (
              <XCircle className="h-4 w-4 text-red-600" />
            )}
            <span>{title}</span>
          </div>
          <span className="text-[11px] font-mono px-2.5 py-0.5 rounded-full bg-white dark:bg-slate-900 border border-slate-200 dark:border-white/[0.1]">
            {rep.mode} ({rep.detected_format.toUpperCase()})
          </span>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs mt-3 tabular-nums">
          <div>
            Samples: <strong>{rep.sample_count}</strong>
          </div>
          <div>
            Bodies: <strong>{rep.has_response_data ? "Yes" : "Missing"}</strong>
          </div>
          <div>
            Req Headers: <strong>{rep.has_request_headers ? "Yes" : "Missing"}</strong>
          </div>
          <div>
            Resp Headers: <strong>{rep.has_response_headers ? "Yes" : "Missing"}</strong>
          </div>
        </div>
        {!isFull && (
          <div className="mt-3 space-y-2">
            {rep.reasons.map((r, i) => (
              <p key={i} className="text-xs text-red-800 dark:text-red-200">
                {r}
              </p>
            ))}
            <p className="text-xs text-slate-600 dark:text-slate-300">{rep.guidance}</p>
            <div className="relative rounded-lg bg-slate-900 text-slate-100 p-3 text-xs font-mono overflow-x-auto">
              <button
                type="button"
                onClick={() => copySnippet(rep.recommended_properties)}
                className="absolute top-2 right-2 inline-flex items-center gap-1 rounded bg-slate-700 hover:bg-slate-600 px-2 py-1 text-[11px]"
              >
                <Copy className="h-3 w-3" /> Copy
              </button>
              <pre>{rep.recommended_properties}</pre>
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          New Correlation Job
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">
          Upload two runs of the same business flow to extract dynamic values and generate JMX.
        </p>
      </div>

      {/* Stepper */}
      <ol className="grid grid-cols-2 sm:grid-cols-5 gap-2">
        {STEPS.map((label, idx) => (
          <li
            key={label}
            className={`rounded-xl border px-3 py-2.5 text-xs font-semibold text-center transition-colors ${
              idx === step
                ? "border-brand-500 bg-brand-50 text-brand-700 ring-1 ring-brand-500/20 dark:bg-brand-500/15 dark:text-brand-200"
                : idx < step
                ? "border-emerald-200 bg-emerald-50/70 text-emerald-700 dark:border-emerald-800/70 dark:bg-emerald-950/30 dark:text-emerald-300"
                : "border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] text-slate-500"
            }`}
          >
            {label}
          </li>
        ))}
      </ol>

      <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111827] p-6 shadow-card">
        {step === 0 && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {[
                {
                  label: "Run 1 XML JTL",
                  file: run1File,
                  setter: setRun1File,
                  id: "run1-input",
                  hint: "Drag & drop XML JTL here, or click to browse",
                },
                {
                  label: "Run 2 XML JTL",
                  file: run2File,
                  setter: setRun2File,
                  id: "run2-input",
                  hint: "Optional — if omitted, Run 1 is used to detect server-sourced & daily tokens",
                },
              ].map((slot) => (
                <label
                  key={slot.id}
                  htmlFor={slot.id}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    const dropped = e.dataTransfer.files?.[0];
                    if (dropped) slot.setter(dropped);
                  }}
                  className={`cursor-pointer rounded-xl border-2 border-dashed p-6 flex flex-col items-center text-center transition-colors ${
                    slot.file
                      ? "border-emerald-400 bg-emerald-50/40 dark:border-emerald-700 dark:bg-emerald-950/20"
                      : "border-slate-200 dark:border-white/[0.12] hover:border-brand-500 bg-slate-50/50 dark:bg-white/[0.01]"
                  }`}
                >
                  <UploadCloud
                    className={`h-8 w-8 mb-2 ${
                      slot.file ? "text-emerald-600" : "text-brand-600 dark:text-brand-400"
                    }`}
                  />
                  <span className="font-semibold text-sm">{slot.label}</span>
                  <span className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    {slot.file
                      ? `${slot.file.name} (${(slot.file.size / 1024).toFixed(1)} KB)`
                      : slot.hint}
                  </span>
                  <input
                    id={slot.id}
                    type="file"
                    accept=".xml,.jtl"
                    className="hidden"
                    onChange={(e) => slot.setter(e.target.files?.[0] || null)}
                  />
                </label>
              ))}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.08] bg-slate-50/50 dark:bg-white/[0.02] p-4">
                <label
                  className="flex items-center gap-2 text-xs font-semibold mb-1.5"
                  htmlFor="recorded-jmx-upload"
                >
                  <FileCode className="h-4 w-4 text-brand-600 dark:text-brand-400" />
                  Optional Non-Correlated JMX (for Transaction Controllers)
                </label>
                <div className="flex items-center gap-2">
                  <input
                    id="recorded-jmx-upload"
                    type="file"
                    accept=".jmx,.xml"
                    onChange={(e) => setRecordedJmxFile(e.target.files?.[0] || null)}
                    className="text-xs text-slate-600 dark:text-slate-300 file:mr-3 file:rounded-md file:border-0 file:bg-brand-50 file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-brand-700 dark:file:bg-brand-500/20 dark:file:text-brand-200"
                  />
                  {recordedJmxFile && (
                    <button
                      type="button"
                      onClick={() => setRecordedJmxFile(null)}
                      className="text-xs text-red-600 hover:underline"
                    >
                      Clear
                    </button>
                  )}
                </div>
                <p className="text-[11px] text-slate-500 mt-1.5">
                  Maps kept APIs automatically into the Transaction Controllers from your recorded script.
                </p>
              </div>

              <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.08] bg-slate-50/50 dark:bg-white/[0.02] p-4">
                <label
                  className="flex items-center gap-2 text-xs font-semibold mb-1.5"
                  htmlFor="inputs-csv-upload"
                >
                  <FileSpreadsheet className="h-4 w-4 text-emerald-600" />
                  Optional Inputs CSV (field, run1_value, run2_value, where_used)
                </label>
                <input
                  id="inputs-csv-upload"
                  type="file"
                  accept=".csv"
                  onChange={(e) => setInputsFile(e.target.files?.[0] || null)}
                  className="text-xs text-slate-600 dark:text-slate-300 file:mr-3 file:rounded-md file:border-0 file:bg-slate-200/70 file:px-2.5 file:py-1 file:text-xs file:font-medium dark:file:bg-slate-800 dark:file:text-slate-200"
                />
              </div>
            </div>

            {uploading && (
              <div className="space-y-1.5">
                <div className="flex justify-between text-xs font-medium">
                  <span>Uploading &amp; checking readiness...</span>
                  <span className="tabular-nums">{uploadPct}%</span>
                </div>
                <div className="h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-brand-600 transition-all"
                    style={{ width: `${uploadPct}%` }}
                  />
                </div>
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="button"
                disabled={uploading || !run1File}
                onClick={handleUpload}
                className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-5 py-2.5 text-sm font-medium disabled:opacity-50 shadow-sm transition-colors"
              >
                {uploading ? "Uploading..." : "Upload & Check Readiness"}
              </button>
            </div>
          </div>
        )}

        {step === 1 && job && (
          <div className="space-y-4">
            {renderReadinessCard("Run 1 Readiness", job.readiness_run1)}
            {renderReadinessCard("Run 2 Readiness", job.readiness_run2)}
            {job.has_recorded_jmx && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 dark:border-emerald-800 dark:bg-emerald-950/30 p-3 text-xs text-emerald-900 dark:text-emerald-200 flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
                <span>
                  Non-correlated JMX attached — Transaction Controllers will be mapped automatically from your recorded script.
                </span>
              </div>
            )}

            <div className="flex justify-between pt-2">
              <button
                type="button"
                onClick={() => setStep(0)}
                className="rounded-lg border border-slate-200 dark:border-white/[0.1] px-4 py-2 text-sm"
              >
                Re-upload Files
              </button>
              <button
                type="button"
                disabled={job.mode !== "FULL"}
                onClick={() => {
                  setStep(2);
                  if (userInputs.length === 0) {
                    void detectDifferingInputs();
                  }
                }}
                className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-5 py-2 text-sm font-medium disabled:opacity-40 shadow-sm"
              >
                Continue to Inputs
              </button>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="font-semibold text-sm">User Input Parameters</h2>
                <p className="text-xs text-slate-500">
                  Values typed in Run 1 &amp; Run 2 become <code>{"${dp_field}"}</code> fed by{" "}
                  <code>users.csv</code> or Test Plan UDVs.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={detectingInputs}
                  onClick={detectDifferingInputs}
                  className="rounded-lg border border-brand-300 dark:border-brand-700 text-brand-700 dark:text-brand-200 px-3 py-1.5 text-xs font-medium hover:bg-brand-50 dark:hover:bg-brand-900/30 disabled:opacity-50"
                >
                  {detectingInputs ? "Detecting..." : "Detect Inputs from JTLs"}
                </button>
                <label className="cursor-pointer rounded-lg border border-slate-200 dark:border-white/[0.1] px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800">
                  Import CSV
                  <input type="file" accept=".csv" className="hidden" onChange={handleCsvTextImport} />
                </label>
                <button
                  type="button"
                  onClick={() =>
                    setUserInputs((prev) => [
                      ...prev,
                      { field: "", run1_value: "", run2_value: "", where_used: "" },
                    ])
                  }
                  className="inline-flex items-center gap-1 rounded-lg bg-slate-900 dark:bg-slate-700 text-white px-3 py-1.5 text-xs font-medium"
                >
                  <Plus className="h-3.5 w-3.5" /> Add Row
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs">
              <span className="font-medium text-slate-600 dark:text-slate-300">
                Parameterization Output:
              </span>
              <select
                value={paramMode}
                onChange={(e) => setParamMode(e.target.value as "csv" | "udv")}
                className="rounded-lg border border-slate-200 dark:border-white/[0.1] bg-white dark:bg-slate-900 px-3 py-1.5 text-xs"
              >
                <option value="csv">CSV Data Set Config (data/users.csv)</option>
                <option value="udv">User Defined Variables (TestPlan)</option>
              </select>
            </div>

            <div className="overflow-x-auto border border-slate-200/80 dark:border-white/[0.08] rounded-lg">
              <table className="w-full text-sm">
                <thead className="bg-slate-50/80 dark:bg-white/[0.02] text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-3 py-2 text-left">Field</th>
                    <th className="px-3 py-2 text-left">Run 1 Value</th>
                    <th className="px-3 py-2 text-left">Run 2 Value</th>
                    <th className="px-3 py-2 text-left">Where Used</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                  {userInputs.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-3 py-4 text-center text-xs text-slate-500">
                        No user input rows added yet.
                      </td>
                    </tr>
                  ) : (
                    userInputs.map((row, idx) => (
                      <tr key={idx}>
                        <td className="p-2">
                          <input
                            value={row.field}
                            onChange={(e) =>
                              setUserInputs((prev) =>
                                prev.map((r, i) => (i === idx ? { ...r, field: e.target.value } : r))
                              )
                            }
                            placeholder="username"
                            className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs font-mono"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            value={row.run1_value}
                            onChange={(e) =>
                              setUserInputs((prev) =>
                                prev.map((r, i) =>
                                  i === idx ? { ...r, run1_value: e.target.value } : r
                                )
                              )
                            }
                            placeholder="alice"
                            className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs font-mono"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            value={row.run2_value}
                            onChange={(e) =>
                              setUserInputs((prev) =>
                                prev.map((r, i) =>
                                  i === idx ? { ...r, run2_value: e.target.value } : r
                                )
                              )
                            }
                            placeholder="bob"
                            className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs font-mono"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            value={row.where_used}
                            onChange={(e) =>
                              setUserInputs((prev) =>
                                prev.map((r, i) =>
                                  i === idx ? { ...r, where_used: e.target.value } : r
                                )
                              )
                            }
                            placeholder="POST /login"
                            className="w-full rounded border border-slate-200 dark:border-white/[0.1] bg-transparent px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="p-2 text-right">
                          <button
                            type="button"
                            onClick={() =>
                              setUserInputs((prev) => prev.filter((_, i) => i !== idx))
                            }
                            className="text-red-500 hover:text-red-700"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium mb-1">
                  Optional Transaction Names (comma-separated, in order)
                </label>
                <input
                  value={txNamesRaw}
                  onChange={(e) => setTxNamesRaw(e.target.value)}
                  placeholder="Login, Order"
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Optional App Host Override
                </label>
                <input
                  value={appHost}
                  onChange={(e) => setAppHost(e.target.value)}
                  placeholder="https://app.example.local:8080"
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
            </div>

            <div className="flex justify-between pt-2">
              <button
                type="button"
                onClick={() => setStep(1)}
                className="rounded-lg border border-slate-200 dark:border-white/[0.1] px-4 py-2 text-sm"
              >
                Back
              </button>
              <button
                type="button"
                disabled={detectingInputs}
                onClick={() => setStep(3)}
                className="rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-5 py-2 text-sm font-medium disabled:opacity-50"
              >
                {detectingInputs ? "Detecting Inputs..." : "Continue to Filters & Rules"}
              </button>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-sm">Filters &amp; Correlation Rules</h2>
              <button
                type="button"
                onClick={resetDefaults}
                className="inline-flex items-center gap-1 text-xs text-slate-600 dark:text-slate-300 hover:underline"
              >
                <RotateCcw className="h-3.5 w-3.5" /> Reset to defaults
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium mb-1">
                  Include Hosts Allowlist (optional, comma-separated)
                </label>
                <input
                  value={includeHosts}
                  onChange={(e) => setIncludeHosts(e.target.value)}
                  placeholder="app.example.com, api.example.com"
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Exclude Content-Types (glob, comma-separated)
                </label>
                <input
                  value={excludeContentTypes}
                  onChange={(e) => setExcludeContentTypes(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Exclude Extensions (comma-separated)
                </label>
                <input
                  value={excludeExtensions}
                  onChange={(e) => setExcludeExtensions(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Exclude Methods (comma-separated, e.g. OPTIONS)
                </label>
                <input
                  value={excludeMethods}
                  onChange={(e) => setExcludeMethods(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Exclude Hosts (glob, comma-separated)
                </label>
                <input
                  value={excludeHosts}
                  onChange={(e) => setExcludeHosts(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Think Time Transaction Gap (ms)
                </label>
                <input
                  type="number"
                  value={thinkGapMs}
                  onChange={(e) => setThinkGapMs(Number(e.target.value))}
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Minimum Unconfirmed Value Length
                </label>
                <input
                  type="number"
                  value={minValLen}
                  onChange={(e) => setMinValLen(Number(e.target.value))}
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">
                  Alignment Confidence Threshold (0.50 - 1.00)
                </label>
                <input
                  type="number"
                  step="0.05"
                  min="0.3"
                  max="1"
                  value={alignThreshold}
                  onChange={(e) => setAlignThreshold(Number(e.target.value))}
                  className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium mb-1">
                Exclude URL Regex (one per line)
              </label>
              <textarea
                rows={2}
                value={excludeRegex}
                onChange={(e) => setExcludeRegex(e.target.value)}
                placeholder=".*favicon\.ico.*"
                className="w-full rounded-lg border border-slate-200 dark:border-white/[0.1] bg-transparent px-3 py-2 text-sm font-mono"
              />
            </div>

            {job && (
              <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.08] bg-slate-50/70 dark:bg-white/[0.02] p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold text-slate-800 dark:text-slate-100">
                    <Filter className="h-4 w-4 text-brand-600" />
                    <span>Live Filter &amp; Host Preview (from uploaded XMLs)</span>
                  </div>
                  <button
                    type="button"
                    disabled={previewLoading}
                    onClick={() => void refreshFilterPreview()}
                    className="rounded-lg border border-brand-300 dark:border-brand-700 text-brand-700 dark:text-brand-200 px-3 py-1 text-xs font-medium hover:bg-brand-50 dark:hover:bg-brand-900/30 disabled:opacity-50"
                  >
                    {previewLoading ? "Inspecting XMLs..." : "Refresh Filter Preview"}
                  </button>
                </div>

                {filterPreview && (
                  <>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
                      <div className="rounded-lg bg-white dark:bg-[#111827] border border-slate-200/70 dark:border-white/[0.06] px-3 py-2">
                        Run 1 Kept:{" "}
                        <strong className="tabular-nums">
                          {filterPreview.kept_run1}/{filterPreview.total_run1}
                        </strong>{" "}
                        <span className="text-slate-500">
                          ({filterPreview.filtered_run1} filtered)
                        </span>
                      </div>
                      <div className="rounded-lg bg-white dark:bg-[#111827] border border-slate-200/70 dark:border-white/[0.06] px-3 py-2">
                        Run 2 Kept:{" "}
                        <strong className="tabular-nums">
                          {filterPreview.kept_run2}/{filterPreview.total_run2}
                        </strong>{" "}
                        <span className="text-slate-500">
                          ({filterPreview.filtered_run2} filtered)
                        </span>
                      </div>
                      <div
                        className={`rounded-lg border px-3 py-2 ${
                          filterPreview.alignment_passed
                            ? "bg-emerald-50/70 border-emerald-200 text-emerald-800 dark:bg-emerald-950/30 dark:border-emerald-800 dark:text-emerald-200"
                            : "bg-amber-50/70 border-amber-200 text-amber-900 dark:bg-amber-950/30 dark:border-amber-800 dark:text-amber-200"
                        }`}
                      >
                        Alignment:{" "}
                        <strong>
                          {filterPreview.alignment_passed ? "PASS" : "CHECK"} (
                          {(filterPreview.alignment_confidence * 100).toFixed(0)}%)
                        </strong>
                      </div>
                    </div>

                    {!filterPreview.alignment_passed && filterPreview.alignment_message && (
                      <p className="text-xs text-amber-800 dark:text-amber-200">
                        {filterPreview.alignment_message}
                      </p>
                    )}

                    <div className="flex flex-wrap gap-2 border-b border-slate-200/70 dark:border-white/[0.06] pb-2 text-xs">
                      <button
                        type="button"
                        onClick={() => setPreviewTab("hosts")}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          previewTab === "hosts"
                            ? "bg-brand-600 text-white"
                            : "text-slate-600 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-white/[0.06]"
                        }`}
                      >
                        Discovered Hosts ({filterPreview.hosts.length})
                      </button>
                      <button
                        type="button"
                        onClick={() => setPreviewTab("kept")}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          previewTab === "kept"
                            ? "bg-brand-600 text-white"
                            : "text-slate-600 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-white/[0.06]"
                        }`}
                      >
                        Kept ({filterPreview.kept_run1})
                      </button>
                      <button
                        type="button"
                        onClick={() => setPreviewTab("filtered")}
                        className={`rounded-md px-2.5 py-1 font-medium ${
                          previewTab === "filtered"
                            ? "bg-brand-600 text-white"
                            : "text-slate-600 dark:text-slate-300 hover:bg-slate-200/60 dark:hover:bg-white/[0.06]"
                        }`}
                      >
                        Filtered Out ({filterPreview.filtered_run1})
                      </button>
                    </div>

                    {previewTab === "hosts" && (
                      <div className="max-h-56 overflow-y-auto rounded-lg border border-slate-200/70 dark:border-white/[0.06] bg-white dark:bg-[#111827]">
                        <table className="w-full text-xs">
                          <thead className="bg-slate-50 dark:bg-white/[0.03] text-slate-500">
                            <tr>
                              <th className="px-3 py-2 text-left">Host</th>
                              <th className="px-3 py-2 text-left">R1 / R2</th>
                              <th className="px-3 py-2 text-left">Status</th>
                              <th className="px-3 py-2 text-left">Sample Paths</th>
                              <th className="px-3 py-2 text-right">Quick Filter</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                            {filterPreview.hosts.map((h) => {
                              const isIncluded = splitCsv(includeHosts).some(
                                (v) => v.toLowerCase() === h.host.toLowerCase()
                              );
                              return (
                                <tr key={h.host}>
                                  <td className="px-3 py-1.5 font-mono font-medium">
                                    {h.host}
                                    {h.port ? `:${h.port}` : ""}
                                  </td>
                                  <td className="px-3 py-1.5 tabular-nums">
                                    {h.run1_total} / {h.run2_total}
                                  </td>
                                  <td className="px-3 py-1.5">
                                    <span
                                      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                                        h.status === "kept"
                                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200"
                                          : h.status === "mixed"
                                          ? "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"
                                          : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                                      }`}
                                    >
                                      {h.status} ({h.kept_count} kept)
                                    </span>
                                  </td>
                                  <td className="px-3 py-1.5 font-mono truncate max-w-[200px]">
                                    {h.sample_paths.slice(0, 2).join(", ")}
                                  </td>
                                  <td className="px-3 py-1.5 text-right whitespace-nowrap space-x-1.5">
                                    <button
                                      type="button"
                                      onClick={() => handleKeepOnlyHost(h.host)}
                                      className="rounded border border-brand-300 dark:border-brand-700 px-2 py-0.5 text-[11px] font-medium text-brand-700 dark:text-brand-200 hover:bg-brand-50 dark:hover:bg-brand-900/30"
                                    >
                                      {isIncluded ? "Included" : "Keep Only"}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => handleToggleExcludeHost(h.host)}
                                      className="rounded border border-slate-200 dark:border-white/[0.1] px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                                    >
                                      {h.status === "excluded" ? "Restore" : "Exclude"}
                                    </button>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {previewTab === "kept" && (
                      <div className="max-h-56 overflow-y-auto rounded-lg border border-slate-200/70 dark:border-white/[0.06] bg-white dark:bg-[#111827]">
                        <table className="w-full text-xs">
                          <thead className="bg-slate-50 dark:bg-white/[0.03] text-slate-500">
                            <tr>
                              <th className="px-3 py-2 text-left">Method</th>
                              <th className="px-3 py-2 text-left">Host</th>
                              <th className="px-3 py-2 text-left">Path</th>
                              <th className="px-3 py-2 text-left">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                            {filterPreview.kept_preview.map((k) => (
                              <tr key={k.index}>
                                <td className="px-3 py-1 font-mono">{k.method}</td>
                                <td className="px-3 py-1 font-mono">{k.host}</td>
                                <td className="px-3 py-1 font-mono truncate max-w-xs" title={k.url}>
                                  {k.path}
                                </td>
                                <td className="px-3 py-1 tabular-nums">{k.status_code || "-"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {previewTab === "filtered" && (
                      <div className="max-h-56 overflow-y-auto rounded-lg border border-slate-200/70 dark:border-white/[0.06] bg-white dark:bg-[#111827]">
                        <table className="w-full text-xs">
                          <thead className="bg-slate-50 dark:bg-white/[0.03] text-slate-500">
                            <tr>
                              <th className="px-3 py-2 text-left">Method</th>
                              <th className="px-3 py-2 text-left">URL</th>
                              <th className="px-3 py-2 text-left">Rule</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-white/[0.05]">
                            {filterPreview.filtered_preview.map((f) => (
                              <tr key={`${f.index}-${f.url}`}>
                                <td className="px-3 py-1 font-mono">{f.method}</td>
                                <td className="px-3 py-1 font-mono truncate max-w-xs" title={f.url}>
                                  {f.url}
                                </td>
                                <td className="px-3 py-1 text-slate-500">{f.rule}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            <div className="flex flex-col gap-2">
              <label className="inline-flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={maskSensitive}
                  onChange={(e) => setMaskSensitive(e.target.checked)}
                />
                Mask sensitive tokens, passwords, and Authorization headers in UI/reports
              </label>
              <label className="inline-flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={detectSameValueTokens}
                  onChange={(e) => setDetectSameValueTokens(e.target.checked)}
                />
                Detect same-value server tokens &amp; daily dates (for same-day / single-run recordings)
              </label>
            </div>

            <div className="flex justify-between pt-2">
              <button
                type="button"
                onClick={() => setStep(2)}
                className="rounded-lg border border-slate-200 dark:border-white/[0.1] px-4 py-2 text-sm"
              >
                Back
              </button>
              <button
                type="button"
                onClick={handleStartPipeline}
                className="inline-flex items-center gap-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white px-5 py-2 text-sm font-medium shadow-sm"
              >
                <Play className="h-4 w-4" /> Run Correlation Pipeline
              </button>
            </div>
          </div>
        )}

        {step === 4 && job && (
          <div className="space-y-6 py-4">
            <div className="text-center">
              <h2 className="text-lg font-semibold">
                {job.status === "failed" ? "Pipeline Stopped" : "Processing Correlation Pipeline"}
              </h2>
              <p className="text-xs text-slate-500 mt-1">Current stage: {job.stage}</p>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-6 gap-2">
              {PIPELINE_STAGES.map((st, idx) => {
                const curIdx = PIPELINE_STAGES.indexOf(job.stage);
                const done = job.status === "done" || job.status === "review" || curIdx > idx;
                const active = job.stage === st && job.status === "running";
                return (
                  <div
                    key={st}
                    className={`rounded-xl border p-3 text-center text-xs font-medium ${
                      done
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-300"
                        : active
                        ? "border-brand-500 bg-brand-50 text-brand-700 animate-pulse dark:bg-brand-900/30 dark:text-brand-200"
                        : "border-slate-200 dark:border-white/[0.06] text-slate-500"
                    }`}
                  >
                    {st}
                  </div>
                );
              })}
            </div>

            {job.status === "failed" && (
              <div className="rounded-xl border border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950/40 p-4 text-sm text-red-900 dark:text-red-100 whitespace-pre-wrap">
                {job.error_message}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
