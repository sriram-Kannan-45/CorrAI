package com.corrai.realtime.jmeter;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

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

        public String reason = "";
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

        public Map<String, String> paths = new LinkedHashMap<>();
    }

    /**
     * Real-time recording session options sent via {@code start_session.config_overrides}.
     */
    public static final class RealtimeFilterConfig {
        public String includeHosts = "";
        public String excludeHosts = "";
        public boolean detectClientFunctions = true;
        public boolean preferCssAndBoundary = true;
        public boolean correlateCookies = false;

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
            overrides.put("realtime", realtime);
            return overrides;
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
