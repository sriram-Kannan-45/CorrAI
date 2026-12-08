# Architecture & Design Decisions

This document records design choices made during the implementation of CorrelateIQ.

## M1 — Repo Scaffold, Config, Models, Ingestion, and Synthetic Fixtures

1. **Streaming XML parsing with nested `<httpSample>` handling (`correlateiq/ingest.py`)**
   - JMeter JTL XML files nest embedded resources and redirect hops as `<httpSample>` or `<sample>` elements inside a top-level sample.
   - `lxml.etree.iterparse(..., events=("start", "end"))` tracks a `sample_depth` counter. Only when `sample_depth` returns to `1` (top-level sample end) do we construct the `Sample` model (capturing its direct subresults) and immediately call `elem.clear()` and delete preceding siblings on the parent. This prevents nested subresults from being treated as top-level samples while keeping peak memory bounded on large JTLs.

2. **Content-based readiness check (`FULL` vs `REJECT`)**
   - File extensions are ignored; ingestion inspects leading bytes to distinguish CSV JTL files from XML JTL files (`<testResults>`).
   - CSV JTLs and XML JTLs missing `<responseData>`, `<requestHeader>`, `<responseHeader>`, `<java.net.URL>`, or request body/sampler data (`<queryString>` / `<samplerData>` / `<method>`) return `ReadinessMode.REJECT` with explicit `jmeter.save.saveservice.*` configuration instructions.
   - Note on `subresults`: if `subresults=true` was enabled in JMeter, nested `<httpSample>` elements appear when pages load resources or redirect; because a minimal valid flow without embedded resources may have zero subresults, `has_subresults` is reported as diagnostic info rather than blocking `FULL` readiness when bodies and headers are present.

3. **Pure-Python core engine (`correlateiq/`)**
   - `correlateiq/` depends only on `lxml`, `pydantic`, `rapidfuzz`, `PyYAML`, and `typer` (CLI), with zero web framework or database imports so it runs standalone offline via the CLI or JMeter plugin.

4. **Editable environment isolation**
   - Package metadata in `pyproject.toml` isolates `correlateiq` in `d:\CorrAI2` with `ruff` and `mypy` configured for Python 3.11+.

## M2 — Rebuild, Filters, Alignment, Diff & Classification

5. **Think-time recalculation after filtering**
   - `rebuild_requests` computes raw think time `max(0, this.ts - (prev.ts + prev.t))`. After `filters.py` removes static/third-party fetches, the pipeline recomputes `think_time_ms` across kept requests so background asset downloads do not mask real user think-time gaps used for transaction splitting.

6. **Short-value handling with dual-run confirmation**
   - Short values (`len < min_value_length`, default 6) such as `csrf=AB12` and `orderId=501` are retained during diff extraction and only ignored in `source_finder.py` if they are NOT confirmed at the same location in an earlier response across both runs (and not present in `inputs.csv`).

## M3 & M4 — Source Finder, Extractors, Grouping, Naming, JMX & Report

7. **Apache JMeter 5.6.3 JMX XML schema (`correlateiq/jmx_writer.py`)**
   - Built against Apache JMeter 5.6.x XML test plan conventions (`org.apache.jmeter.save.SaveService` / `TestPlan` / `HTTPSamplerProxy` / `RegexExtractor` / `JSONPostProcessor` / `CSVDataSet` / `TransactionController` / `ResponseAssertion` / `ConstantTimer` / `ResultCollector`).
   - Preserves JMeter's intentional `ResponseAssertion` XML property name `Asserion.test_strings` (from `org.apache.jmeter.assertions.ResponseAssertion.TEST_STRINGS`).
   - Sets `HTTPArgument.always_encode=false` when an argument value contains `${...}` variable references so JMeter does not URL-encode `${var}` syntax.
   - Enables `TransactionController.parent=true` ("Generate parent sample") and `HTTPSampler.follow_redirects=true`.

8. **Extension point `Namer` (`correlateiq/naming.py`)**
   - Defined abstract `Namer` ABC with `RuleBasedNamer` implementation for offline deterministic naming (`TC<nn>_<Action>`, `TC<nn>_<seq>_<METHOD>_<path>`, `EX_<varName>`, `AS_<check>`, `CSV_<file>`, `TM_<Action>_ThinkTime`), leaving `LlmNamer` / RAG providers out of MVP scope.

## Real-World Recording Fixes (Post-M6)

9. **Concurrent/reordered API alignment (`correlateiq/align.py`)**
   - Modern SPAs fire multiple dashboard/background API requests concurrently on page load, causing identical endpoints to complete in different order across two recordings of the same flow.
   - `align_runs` now performs Pass 1 in-order `SequenceMatcher` anchors, Pass 2 global exact `METHOD:normalized_path` pairing (`match_type="reordered"`, confidence `0.95`) for out-of-order concurrent requests, and Pass 3 same-method fuzzy fallback before flagging remaining items as unmatched.

10. **Non-HTTP `<sample>` filtering (`correlateiq/rebuild.py`)**
    - JMeter's recorder can emit empty-URL `<sample>` entries (e.g. failed HTTPS CONNECT tunnels like `host:443` with empty `<java.net.URL>` and `<method>`). `rebuild_requests` skips samples with empty `url` so phantom `GET /` requests are not created.

## Output Structure, Naming, and Parameterization Separation

11. **Mutually exclusive parameterization (`csv` vs `udv`)**
    - `csv` mode stores user-input `dp_*` variables exclusively in `enhanced script/data/users.csv` (or the configured `csv_filename`) via `CSVDataSet` (`${dp_filepath}/data/users.csv`), keeping them out of `TestPlan.user_defined_variables`.
    - `udv` mode stores user-input `dp_*` variables exclusively in `TestPlan.user_defined_variables` and omits `CSVDataSet` and the CSV data file.

12. **Variable & Element Naming Conventions**
    - Correlation variables carry the lowercase snake_case `dc_` prefix (`dc_csrf_token`, `dc_order_id`), and parameterization variables carry the lowercase snake_case `dp_` prefix (`dp_username`, `dp_password`).
    - Thread Group is named `SCR01` with plain numeric thread, ramp-up, and loop counts (`1`), without injecting `*_thread`, `*_iteration`, or `dp_rampup` UDVs into `TestPlan.user_defined_variables`; endpoint defaults (`dp_protocol`, `dp_host`, `dp_port`) and `dp_filepath` (`${__BeanShell(import org.apache.jmeter.services.FileServer; FileServer.getFileServer().getBaseDir();)}`) are placed in `TestPlan.user_defined_variables`.
    - Transaction Controllers use `T{nn}_{Action}` (`T01_Login`, `T02_ApiOrder`), and HTTP Samplers use `{tg}_T{nn}_R{seq}_{path}` (`SCR01_T01_R01_api/demo`).

13. **Structured Output Layout (`enhanced script/` and `log/`)**
    - `write_pipeline_outputs` and `bundle.zip` organize outputs into `enhanced script/final.jmx`, `enhanced script/data/users.csv` (in `csv` mode), `log/run1.xml`, `log/run2.xml`, `report.html`, and `report.csv`.

## Domain Alignment, Cache Manager, and Encoding Defaults

14. **Domain-aware alignment & secondary resource tolerance (`correlateiq/align.py`)**
    - If Run 1 and Run 2 share zero target hosts (`hosts1 & hosts2 == empty`), alignment fails immediately with a domain-mismatch error.
    - When both runs share the primary domain, unmatched extra calls from secondary/non-shared hosts in one recording do not trigger an alignment threshold failure, and coverage is evaluated against `min(eff_len1, eff_len2)`.

15. **HTTP Cache Manager & Default Encodings (`correlateiq/jmx_writer.py`, `config.default.yaml`)**
    - `generate_jmx` includes `<CacheManager>` (`clearEachIteration=true`) alongside `<CookieManager>` in every TestPlan.
    - Default `correlation.check_encodings` is `["raw", "url", "html"]` (Base64 disabled by default).
