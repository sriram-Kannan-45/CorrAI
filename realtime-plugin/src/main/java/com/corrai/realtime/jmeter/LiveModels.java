package com.corrai.realtime.jmeter;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.prefs.Preferences;

/**
 * Jackson data transfer objects matching {@code correlateiq/realtime.py} NDJSON payloads.
 */
public final class LiveModels {

    private LiveModels() {}

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class LiveSamplePayload {
        @JsonProperty("sample_id")
        public String sampleId = "";

        public int seq;
        public long ts;
        public long t;
        public String label = "";
        public String rc = "";
        public String rm = "";

        @JsonProperty("thread_name")
        public String threadName = "";

        public boolean success = true;
        public String url = "";
        public String method = "";

        @JsonProperty("query_string")
        public String queryString = "";

        @JsonProperty("request_header_raw")
        public String requestHeaderRaw = "";

        @JsonProperty("response_header_raw")
        public String responseHeaderRaw = "";

        @JsonProperty("response_data")
        public String responseData = "";

        public String cookies = "";

        @JsonProperty("sampler_data")
        public String samplerData = "";

        @JsonProperty("has_cookie_manager")
        public boolean hasCookieManager = true;

        @JsonProperty("filtered_by_jmeter")
        public boolean filteredByJMeter = false;

        @JsonProperty("disabled_redirect_hop")
        public boolean disabledRedirectHop = false;

        @JsonProperty("parent_sample_id")
        public String parentSampleId;

        public List<LiveSamplePayload> subresults = new ArrayList<>();
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class ExtractorSpec {
        @JsonProperty("correlation_id")
        public String correlationId = "";

        @JsonProperty("source_sample_id")
        public String sourceSampleId = "";

        @JsonProperty("extractor_name")
        public String extractorName = "";

        @JsonProperty("extractor_type")
        public String extractorType = "RegexExtractor";

        @JsonProperty("var_name")
        public String varName = "";

        public String expression = "";

        @JsonProperty("css_attribute")
        public String cssAttribute = "";

        @JsonProperty("left_boundary")
        public String leftBoundary = "";

        @JsonProperty("right_boundary")
        public String rightBoundary = "";

        @JsonProperty("match_number")
        public int matchNumber = 1;

        @JsonProperty("match_count")
        public Integer matchCount;

        @JsonProperty("default_value")
        public String defaultValue = "";

        @JsonProperty("scope_target")
        public String scopeTarget = "body";

        @JsonProperty("scope_all_subsamples")
        public boolean scopeAllSubsamples = false;

        public String comment = "";
        public double confidence = 0.0;
        public String reason = "";
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class ReplacementSpec {
        @JsonProperty("correlation_id")
        public String correlationId = "";

        @JsonProperty("target_sample_id")
        public String targetSampleId = "";

        public String location = "";

        @JsonProperty("field_name")
        public String fieldName = "";

        @JsonProperty("field_path")
        public String fieldPath = "";

        @JsonProperty("literal_value")
        public String literalValue = "";

        @JsonProperty("encoded_variants")
        public List<String> encodedVariants = new ArrayList<>();

        public String replacement = "";

        @JsonProperty("is_client_function")
        public boolean isClientFunction = false;

        @JsonProperty("is_parameter")
        public boolean isParameter = false;

        public String reason = "";
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class ParameterSpec {
        public String id = "";
        public String field = "";

        @JsonProperty("run1_value")
        public String run1Value = "";

        @JsonProperty("run2_value")
        public String run2Value = "";

        @JsonProperty("used_in_requests")
        public List<Integer> usedInRequests = new ArrayList<>();

        public String reason = "";
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class EndpointDefaultsSpec {
        public String protocol = "";
        public String host = "";
        public String port = "";

        @JsonProperty("matches_default")
        public boolean matchesDefault = true;
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class CorrelationSummary {
        public String id = "";

        @JsonProperty("var_name")
        public String varName = "";

        @JsonProperty("correlation_type")
        public String correlationType = "correlation";

        @JsonProperty("source_request_index")
        public Integer sourceRequestIndex;

        @JsonProperty("source_request_label")
        public String sourceRequestLabel = "";

        @JsonProperty("extractor_type")
        public String extractorType = "";

        public String expression = "";

        @JsonProperty("css_attribute")
        public String cssAttribute = "";

        @JsonProperty("left_boundary")
        public String leftBoundary = "";

        @JsonProperty("right_boundary")
        public String rightBoundary = "";

        @JsonProperty("scope_target")
        public String scopeTarget = "body";

        @JsonProperty("sample_run1")
        public String sampleRun1 = "";

        @JsonProperty("used_in_requests")
        public List<Integer> usedInRequests = new ArrayList<>();

        public double confidence = 0.0;
        public boolean validated = false;
        public String status = "";
        public String reason = "";

        @JsonProperty("suggested_function")
        public String suggestedFunction;
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class SampleAnalysisResponse {
        public String type = "sample_result";

        @JsonProperty("sample_id")
        public String sampleId = "";

        public boolean kept = true;

        @JsonProperty("filter_rule")
        public String filterRule = "";

        @JsonProperty("filter_reason")
        public String filterReason = "";

        @JsonProperty("attached_to_parent_id")
        public String attachedToParentId;

        @JsonProperty("add_extractors")
        public List<ExtractorSpec> addExtractors = new ArrayList<>();

        public List<ReplacementSpec> replacements = new ArrayList<>();
        public List<CorrelationSummary> correlations = new ArrayList<>();
        public List<ParameterSpec> parameters = new ArrayList<>();

        @JsonProperty("endpoint_defaults")
        public EndpointDefaultsSpec endpointDefaults;

        @JsonProperty("sampler_action")
        public String samplerAction = "";

        @JsonProperty("sampler_path_slug")
        public String samplerPathSlug = "";

        @JsonProperty("users_csv")
        public String usersCsv = "";

        public List<String> warnings = new ArrayList<>();

        @JsonProperty("latency_ms")
        public double latencyMs = 0.0;
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    public static final class WorkerResponse {
        public String type = "";
        public String version = "";
        public String message = "";

        @JsonProperty("kept_count")
        public int keptCount;

        @JsonProperty("filtered_count")
        public int filteredCount;

        @JsonProperty("correlation_count")
        public int correlationCount;

        @JsonProperty("parameter_count")
        public int parameterCount;

        public Map<String, String> paths = new LinkedHashMap<>();
    }

    /**
     * Real-time recording session options sent via {@code start_session.config_overrides}
     * and persisted across JMeter sessions.
     */
    public static final class RealtimeFilterConfig {
        private static final Preferences PREFS =
                Preferences.userNodeForPackage(RealtimeFilterConfig.class);

        public String includeHosts = "";
        public String excludeHosts = "";
        public boolean detectClientFunctions = true;
        public boolean preferCssAndBoundary = true;
        public boolean correlateCookies = true;
        public boolean autoParameterize = true;
        public String paramMode = "csv";
        public String csvFilename = "data/users.csv";
        public boolean autoNaming = true;
        public String scriptPrefix = "SCR01";
        public String transactionPattern = "{tg}_T{nn}";
        public String samplerPattern = "{tg}_T{nn}_R{seq}";
        public boolean removeFilteredSamplers = true;
        public boolean hideWhileRecording = true;

        public static RealtimeFilterConfig loadSavedDefaults() {
            RealtimeFilterConfig cfg = new RealtimeFilterConfig();
            cfg.includeHosts = PREFS.get("rt.includeHosts", "");
            cfg.excludeHosts = PREFS.get("rt.excludeHosts", "");
            cfg.detectClientFunctions = PREFS.getBoolean("rt.detectClientFunctions", true);
            cfg.preferCssAndBoundary = PREFS.getBoolean("rt.preferCssAndBoundary", true);
            cfg.correlateCookies = PREFS.getBoolean("rt.v2.correlateCookies", true);
            cfg.autoParameterize = PREFS.getBoolean("rt.autoParameterize", true);
            cfg.paramMode = PREFS.get("rt.paramMode", "csv");
            cfg.csvFilename = PREFS.get("rt.csvFilename", "data/users.csv");
            cfg.autoNaming = PREFS.getBoolean("rt.autoNaming", true);
            cfg.scriptPrefix = PREFS.get("rt.v2.scriptPrefix", "SCR01");
            cfg.transactionPattern = PREFS.get("rt.v2.transactionPattern", "{tg}_T{nn}");
            cfg.samplerPattern = PREFS.get("rt.v2.samplerPattern", "{tg}_T{nn}_R{seq}");
            cfg.removeFilteredSamplers = PREFS.getBoolean("rt.removeFilteredSamplers", true);
            cfg.hideWhileRecording = PREFS.getBoolean("rt.hideWhileRecording", true);
            return cfg;
        }

        public void savePreferences() {
            PREFS.put("rt.includeHosts", safe(includeHosts));
            PREFS.put("rt.excludeHosts", safe(excludeHosts));
            PREFS.putBoolean("rt.detectClientFunctions", detectClientFunctions);
            PREFS.putBoolean("rt.preferCssAndBoundary", preferCssAndBoundary);
            PREFS.putBoolean("rt.v2.correlateCookies", correlateCookies);
            PREFS.putBoolean("rt.autoParameterize", autoParameterize);
            PREFS.put("rt.paramMode", safe(paramMode).isEmpty() ? "csv" : safe(paramMode));
            PREFS.put("rt.csvFilename", safe(csvFilename).isEmpty() ? "data/users.csv" : safe(csvFilename));
            PREFS.putBoolean("rt.autoNaming", autoNaming);
            PREFS.put("rt.v2.scriptPrefix", safe(scriptPrefix).isEmpty() ? "SCR01" : safe(scriptPrefix));
            PREFS.put(
                    "rt.v2.transactionPattern",
                    safe(transactionPattern).isEmpty() ? "{tg}_T{nn}" : safe(transactionPattern));
            PREFS.put(
                    "rt.v2.samplerPattern",
                    safe(samplerPattern).isEmpty() ? "{tg}_T{nn}_R{seq}" : safe(samplerPattern));
            PREFS.putBoolean("rt.removeFilteredSamplers", removeFilteredSamplers);
            PREFS.putBoolean("rt.hideWhileRecording", hideWhileRecording);
        }

        public Map<String, Object> toConfigOverrides() {
            Map<String, Object> overrides = new LinkedHashMap<>();

            Map<String, Object> filters = new LinkedHashMap<>();
            List<String> inc = splitCommaValues(includeHosts);
            if (!inc.isEmpty()) {
                filters.put("include_hosts", inc);
            }
            List<String> exc = splitCommaValues(excludeHosts);
            if (!exc.isEmpty()) {
                filters.put("exclude_hosts", exc);
            }
            if (!filters.isEmpty()) {
                overrides.put("filters", filters);
            }

            Map<String, Object> realtime = new LinkedHashMap<>();
            realtime.put("enabled", true);
            realtime.put("detect_client_functions", detectClientFunctions);
            realtime.put("prefer_css_and_boundary", preferCssAndBoundary);
            realtime.put("correlate_cookies", correlateCookies);
            realtime.put("auto_parameterize", autoParameterize);
            realtime.put("parameterization_mode", safe(paramMode).isEmpty() ? "csv" : paramMode);
            realtime.put("auto_naming", autoNaming);
            realtime.put("script_prefix", safe(scriptPrefix).isEmpty() ? "SCR01" : scriptPrefix);
            realtime.put(
                    "transaction_pattern",
                    safe(transactionPattern).isEmpty() ? "{tg}_T{nn}" : transactionPattern);
            realtime.put(
                    "sampler_pattern",
                    safe(samplerPattern).isEmpty() ? "{tg}_T{nn}_R{seq}" : samplerPattern);
            realtime.put("remove_filtered_samplers", removeFilteredSamplers);
            overrides.put("realtime", realtime);

            Map<String, Object> parameterization = new LinkedHashMap<>();
            parameterization.put("mode", safe(paramMode).isEmpty() ? "csv" : paramMode);
            parameterization.put(
                    "csv_filename", safe(csvFilename).isEmpty() ? "data/users.csv" : csvFilename);
            overrides.put("parameterization", parameterization);

            return overrides;
        }

        private static String safe(String val) {
            return val == null ? "" : val.trim();
        }

        private static List<String> splitCommaValues(String raw) {
            List<String> list = new ArrayList<>();
            if (raw == null || raw.trim().isEmpty()) {
                return list;
            }
            for (String part : raw.split(",")) {
                String trimmed = part.trim();
                if (!trimmed.isEmpty()) {
                    list.add(trimmed);
                }
            }
            return list;
        }
    }
}
