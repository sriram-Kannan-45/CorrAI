# CorrelateIQ

Offline, deterministic **Apache JMeter JTL-to-JMX** correlation and parameterization studio (Web UI + REST API + CLI).

CorrelateIQ compares **two XML JTL recordings** of the same business flow (`Run 1` and `Run 2`), removes static/third-party noise, aligns concurrent and sequential requests, discovers server-generated dynamic values in earlier responses, validates extractors against both runs, parameterizes user inputs, and builds a clean Apache JMeter 5.6.3 `.jmx` test plan.

- **100% Offline & Deterministic:** Zero LLM calls, zero RAG/embeddings, zero external network requests.
- **Privacy First:** Sensitive tokens, passwords, and `Authorization` values are masked by default in the UI, logs, and HTML/CSV reports.

---

## 1. Capturing Valid JMeter JTL Files

CorrelateIQ requires **XML JTL** files recorded with full request/response bodies and headers. CSV JTLs or XML JTLs missing bodies/headers are rejected with guidance.

Add these lines to JMeter's `bin/user.properties` (or pass via `-J` flags) before recording/running:

```properties
jmeter.save.saveservice.output_format=xml
jmeter.save.saveservice.response_data=true
jmeter.save.saveservice.samplerData=true
jmeter.save.saveservice.requestHeaders=true
jmeter.save.saveservice.responseHeaders=true
jmeter.save.saveservice.url=true
jmeter.save.saveservice.subresults=true
```

Verify any JTL file before running:

```bash
correlateiq check path/to/run1.xml
```

---

## 2. Quick Start (Local)

### Python + API + UI

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate

pip install -e ".[api,dev]"
cd web && npm install && npm run build && cd ..

correlateiq serve --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** (OpenAPI docs at **http://127.0.0.1:8000/docs**).

### Docker Compose

```bash
docker compose up --build
```

Open **http://localhost:8000**.

---

## 3. CLI Usage

```bash
# Check readiness of a JTL file
correlateiq check fixtures/generated/run1.xml

# Run the full pipeline headlessly
correlateiq run \
  --run1 fixtures/generated/run1.xml \
  --run2 fixtures/generated/run2.xml \
  --inputs fixtures/generated/inputs.csv \
  --config config.default.yaml \
  --out ./out
```

### Output Folder Structure (`--out` and `bundle.zip`)

```text
out/
├── enhanced script/
│   ├── final.jmx
│   └── data/
│       └── users.csv         # generated in csv mode
├── log/
│   ├── run1.xml              # copy of Run 1 input log
│   └── run2.xml              # copy of Run 2 input log
├── report.html
└── report.csv
```

---

## 4. Naming & Parameterization Conventions

- **Thread Group:** `SCR01` with threads=`${scr_01_thread}`, loops=`${scr_01_iteration}`, ramp-up=`${dp_rampup}` (each initialized to `1` in `TestPlan` User Defined Variables), plus `dp_filepath=${__BeanShell(import org.apache.jmeter.services.FileServer; FileServer.getFileServer().getBaseDir();)}`.
- **Transaction Controllers:** `T01_<Action>`, `T02_<Action>` (`Generate parent sample` enabled).
- **Samplers:** `SCR01_T01_R01_<path>` (for example, `SCR01_T01_R01_api/demo`).
- **Correlation Variables (`dc_`):** `${dc_csrf_token}`, `${dc_order_id}`, etc. (all lowercase snake_case; extractors named `EX_dc_<var>`).
- **Parameterization Variables (`dp_`):** `${dp_username}`, `${dp_password}`, etc. (all lowercase snake_case).
  - **CSV Mode (`csv`, default):** `dp_*` values live strictly in `enhanced script/data/users.csv` (or the configured CSV path) via `CSVDataSet` (`filename="${dp_filepath}/data/users.csv"`), **not** in `TestPlan` User Defined Variables.
  - **UDV Mode (`udv`):** `dp_*` values live strictly in `TestPlan` User Defined Variables; `CSVDataSet` and `users.csv` are omitted.

---

## 5. Development & Tests

```bash
pytest -v
ruff check correlateiq api fixtures tests
mypy correlateiq api fixtures tests
cd web && npm test
```

---

## 6. Known Limitations

- **Client-side cryptography / HMAC / signatures:** Values computed by client-side JavaScript (nonces, HMAC signatures, encrypted payloads) that do not appear in any earlier server response are flagged as `CLIENT_GENERATED` or `UNKNOWN` under **Needs Review** for manual handling.
- **Pre-load verification required:** Always open the generated `final.jmx` in Apache JMeter and run **1 thread / 1 iteration** first to confirm all extractors, assertions, and session flows succeed against your target environment before scaling load.
