import type {
  CorrelationItem,
  FilterPreviewResponse,
  Job,
  JobListItem,
  Project,
  UserInputRow,
} from "../types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) {
        message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(message);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const api = {
  listProjects: () => requestJson<Project[]>("/api/projects"),

  createProject: (name: string) =>
    requestJson<Project>("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    }),

  updateProject: (projectId: string, name: string) =>
    requestJson<Project>(`/api/projects/${projectId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    }),

  deleteProject: (projectId: string) =>
    requestJson<void>(`/api/projects/${projectId}`, { method: "DELETE" }),

  listJobs: (projectId?: string) =>
    requestJson<JobListItem[]>(
      projectId ? `/api/jobs?project_id=${encodeURIComponent(projectId)}` : "/api/jobs"
    ),

  getJob: (jobId: string) => requestJson<Job>(`/api/jobs/${jobId}`),

  uploadJob: (
    projectId: string,
    run1: File,
    run2: File | null,
    inputs: File | null,
    onProgress?: (pct: number) => void,
    recordedJmx?: File | null
  ): Promise<Job> => {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      form.append("run1", run1);
      if (run2) {
        form.append("run2", run2);
      }
      if (inputs) {
        form.append("inputs", inputs);
      }
      if (recordedJmx) {
        form.append("recorded_jmx", recordedJmx);
      }
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api/projects/${projectId}/jobs`);
      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable && onProgress) {
          onProgress(Math.round((evt.loaded / evt.total) * 100));
        }
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(JSON.parse(xhr.responseText) as Job);
        } else {
          try {
            const err = JSON.parse(xhr.responseText);
            reject(new Error(err?.detail || `Upload failed (${xhr.status})`));
          } catch {
            reject(new Error(`Upload failed (${xhr.status})`));
          }
        }
      };
      xhr.onerror = () => reject(new Error("Network error during upload"));
      xhr.send(form);
    });
  },

  saveJobConfig: (
    jobId: string,
    payload: {
      app_host?: string | null;
      transaction_names?: string[];
      user_inputs?: UserInputRow[];
      param_mode?: "csv" | "udv";
      include_hosts?: string[];
      exclude_hosts?: string[];
      exclude_extensions?: string[];
      exclude_methods?: string[];
      exclude_url_regex?: string[];
      exclude_content_types?: string[];
      think_time_gap_ms?: number;
      min_value_length?: number;
      alignment_min_confidence?: number;
      mask_sensitive?: boolean;
      detect_same_value_tokens?: boolean;
      detect_same_value_dates?: boolean;
    }
  ) =>
    requestJson<Job>(`/api/jobs/${jobId}/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  previewJobFilters: (
    jobId: string,
    payload: {
      app_host?: string | null;
      include_hosts?: string[];
      exclude_hosts?: string[];
      exclude_extensions?: string[];
      exclude_methods?: string[];
      exclude_url_regex?: string[];
      exclude_content_types?: string[];
      alignment_min_confidence?: number;
    }
  ) =>
    requestJson<FilterPreviewResponse>(`/api/jobs/${jobId}/filters/preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  runJob: (jobId: string) =>
    requestJson<Job>(`/api/jobs/${jobId}/run`, { method: "POST" }),

  listCorrelations: (jobId: string) =>
    requestJson<CorrelationItem[]>(`/api/jobs/${jobId}/correlations`),

  patchCorrelation: (
    jobId: string,
    cid: string,
    payload: {
      status?: string;
      expression?: string;
      var_name?: string;
      match_number?: number;
    }
  ) =>
    requestJson<CorrelationItem>(`/api/jobs/${jobId}/correlations/${cid}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  createCorrelation: (
    jobId: string,
    payload: {
      var_name: string;
      source_request_index: number;
      extractor_type: string;
      expression: string;
      match_number?: number;
      scope_target?: string;
      sample_run1?: string;
      sample_run2?: string;
    }
  ) =>
    requestJson<CorrelationItem>(`/api/jobs/${jobId}/correlations`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteCorrelation: (jobId: string, cid: string) =>
    requestJson<void>(`/api/jobs/${jobId}/correlations/${cid}`, { method: "DELETE" }),

  regenerateJob: (jobId: string) =>
    requestJson<Job>(`/api/jobs/${jobId}/regenerate`, { method: "POST" }),

  suggestInputs: (jobId: string) =>
    requestJson<UserInputRow[]>(`/api/jobs/${jobId}/suggest-inputs`),

  updateParameters: (
    jobId: string,
    payload: { user_inputs: UserInputRow[]; param_mode: "csv" | "udv" }
  ) =>
    requestJson<Job>(`/api/jobs/${jobId}/parameters`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  promoteCorrelation: (jobId: string, cid: string) =>
    requestJson<Job>(`/api/jobs/${jobId}/correlations/${cid}/promote`, {
      method: "POST",
    }),

  restoreFiltered: (jobId: string, requestIndex: number) =>
    requestJson<Job>(`/api/jobs/${jobId}/filtered/restore`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ request_index: requestIndex }),
    }),

  moveTransactionRequest: (jobId: string, requestIndex: number, targetTxId: string) =>
    requestJson<Job>(`/api/jobs/${jobId}/transactions/move`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ request_index: requestIndex, target_tx_id: targetTxId }),
    }),

  createTransaction: (jobId: string, name: string) =>
    requestJson<Job>(`/api/jobs/${jobId}/transactions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    }),

  renameTransaction: (jobId: string, txId: string, name: string) =>
    requestJson<Job>(`/api/jobs/${jobId}/transactions/${txId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    }),

  deleteTransaction: (jobId: string, txId: string) =>
    requestJson<Job>(`/api/jobs/${jobId}/transactions/${txId}`, { method: "DELETE" }),

  deleteJob: (jobId: string) =>
    requestJson<void>(`/api/jobs/${jobId}`, { method: "DELETE" }),

  getDefaultSettings: () =>
    requestJson<{ yaml_text: string }>("/api/settings/default"),

  getParsedSettings: () =>
    requestJson<{
      filters?: {
        include_hosts?: string[];
        exclude_hosts?: string[];
        exclude_extensions?: string[];
        exclude_methods?: string[];
        exclude_url_regex?: string[];
        exclude_content_types?: string[];
      };
      grouping?: { think_time_gap_ms?: number };
      diff?: { min_value_length?: number };
      alignment?: { min_confidence?: number };
      correlation?: {
        mask_sensitive?: boolean;
        detect_same_value_tokens?: boolean;
      };
    }>("/api/settings/parsed"),

  updateDefaultSettings: (yaml_text: string) =>
    requestJson<{ yaml_text: string }>("/api/settings/default", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ yaml_text }),
    }),

  purgeAllData: () => requestJson<void>("/api/data", { method: "DELETE" }),
};
