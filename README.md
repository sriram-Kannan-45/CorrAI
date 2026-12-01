# CorrelateIQ

Offline, deterministic **Apache JMeter JTL-to-JMX** auto-correlation and parameterization engine, packaged as an **Apache JMeter Tools Plugin** (`dist/correlateiq-jmeter-plugin.jar`) and **Python CLI** (`correlateiq`).

CorrelateIQ compares two XML JTL recordings (or a single Run 1 recording for same-day dynamic tokens), rebuilds HTTP requests and responses, automatically finds dynamic server tokens (`dc_*`) and user inputs (`dp_*`), wires extractors/managers/assertions/timers, and loads `final.jmx` directly into Apache JMeter — **with zero servers or external APIs required.**

---

## Features

- **100% Offline & Deterministic**: No web server, database, cloud call, or LLM needed.
- **Native JMeter Tools Plugin**: Launches via **Tools → CorrelateIQ Auto-Correlate...** with a resizable, scrollable UI (**Configuration & Filters** + **Execution Log**) and auto-loads `final.jmx` directly into your active JMeter Test Plan.
- **Dual-Run & Single-Run Modes**:
  - **Dual-Run**: Compares **Run 1** vs **Run 2** XML JTLs to isolate dynamic session/CSRF/token values.
  - **Single-Run / Same-Day**: Leave **Run 2** empty to correlate same-day/server-sourced tokens and replace client-generated epoch timestamps (`${__time(...)}`).
- **Traffic Filtering & Filter Preview**: Built-in analytics, CDN, browser telemetry, static asset, and `OPTIONS` filters ([`config.default.yaml`](config.default.yaml)), plus **Inspect Filters** to verify discovered hosts before generating scripts.
- **Mutually Exclusive Parameterization**:
  - `csv` mode: Writes user inputs to `enhanced script/data/users.csv` using `CSVDataSet` (`${dp_filepath}/data/users.csv`).
  - `udv` mode: Writes user inputs directly into `TestPlan` User Defined Variables (`dp_*`) without generating a CSV.
- **Portable Multi-Laptop Discovery**: Automatically locates `.venv\Scripts\correlateiq.exe` across `CORRELATEIQ_BIN`, `Downloads`, `Desktop` (including OneDrive), `Documents`, drive roots, or `PATH`.

---

## Requirements

- **Python**: `3.11+`
- **Apache JMeter**: `5.6.3` (or compatible `5.6.x`)
- **Java**: Java 8+ runtime (JDK 8+ required only if rebuilding the JAR)

---

## Installation

### 1. Install the Python CLI

```powershell
git clone https://github.com/sriram-Kannan-45/CorrAI.git
cd CorrAI

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
```

*(Linux/macOS: `python3 -m venv .venv && source .venv/bin/activate && pip install -e .`)*

### 2. Install the JMeter Plugin JAR (`dist/correlateiq-jmeter-plugin.jar`)

Run inside the cloned `CorrAI` folder to auto-detect JMeter across any laptop/drive and paste [`dist/correlateiq-jmeter-plugin.jar`](dist/correlateiq-jmeter-plugin.jar) into `<JMeter>\lib\ext\`:

**Windows PowerShell (Global Auto-Detect):**
```powershell
$d=[Environment]::GetFolderPath('Desktop'); $j=(@($env:JMETER_HOME,(Get-Command jmeter -EA 0|%{Split-Path(Split-Path $_.Source -Parent) -Parent}))+(@($HOME,$d,(Join-Path $HOME Downloads),(Join-Path $HOME Desktop),'C:\','D:\','E:\','C:\Program Files','C:\tools')|?{Test-Path $_}|%{Get-ChildItem $_ -Dir -Filter '*jmeter*' -Depth 2 -EA 0|%{$_.FullName}})|?{$_ -and (Test-Path (Join-Path $_ 'lib\ext\ApacheJMeter_core.jar'))}|Select -Unique); if(!$j){throw 'JMeter not found. Set JMETER_HOME and retry.'}; $j|%{Copy-Item 'dist\correlateiq-jmeter-plugin.jar' (Join-Path $_ 'lib\ext\correlateiq-jmeter-plugin.jar') -Force -Verbose}
```

**Windows Command Prompt (`cmd.exe` Global Auto-Detect):**
```bat
powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $j=(@($env:JMETER_HOME,(Get-Command jmeter -EA 0|%{Split-Path(Split-Path $_.Source -Parent) -Parent}))+(@($HOME,$d,(Join-Path $HOME Downloads),(Join-Path $HOME Desktop),'C:\','D:\','E:\','C:\Program Files','C:\tools')|?{Test-Path $_}|%{Get-ChildItem $_ -Dir -Filter '*jmeter*' -Depth 2 -EA 0|%{$_.FullName}})|?{$_ -and (Test-Path (Join-Path $_ 'lib\ext\ApacheJMeter_core.jar'))}|Select -Unique); if(!$j){throw 'JMeter not found. Set JMETER_HOME and retry.'}; $j|%{Copy-Item 'dist\correlateiq-jmeter-plugin.jar' (Join-Path $_ 'lib\ext\correlateiq-jmeter-plugin.jar') -Force -Verbose}"
```

**Using the included helper script:**
```powershell
powershell -ExecutionPolicy Bypass -File .\jmeter-plugin\install-to-jmeter.ps1 -JMeterHome "C:\path\to\apache-jmeter-5.6.3"
```

**Linux / macOS:**
```bash
cp dist/correlateiq-jmeter-plugin.jar "${JMETER_HOME:?Set JMETER_HOME first}/lib/ext/correlateiq-jmeter-plugin.jar"
```

Restart Apache JMeter after copying the JAR.

---

## Step 1: Record JTLs in JMeter

CorrelateIQ requires **XML JTL** files with full request/response headers and bodies (`ReadinessMode.FULL`). Ensure these JMeter properties are enabled (e.g., in `user.properties` or via View Results Tree XML output configuration):

```properties
jmeter.save.saveservice.output_format=xml
jmeter.save.saveservice.response_data=true
jmeter.save.saveservice.samplerData=true
jmeter.save.saveservice.requestHeaders=true
jmeter.save.saveservice.responseHeaders=true
jmeter.save.saveservice.url=true
jmeter.save.saveservice.subresults=true
```

Record your user journey once as `run1.xml` (and optionally a second time with different session/test data as `run2.xml`).

---

## Step 2: Use CorrelateIQ Inside JMeter

Open **Tools → CorrelateIQ Auto-Correlate...** in Apache JMeter:

| Field | Required | Description |
| --- | --- | --- |
| **CorrelateIQ CLI** | Yes | Path to `correlateiq.exe` (or `correlateiq` / `.venv` folder). Auto-discovered on startup and saved in preferences. |
| **Run 1 XML JTL \*** | Yes | Primary recorded XML JTL file (`*.xml` / `*.jtl`). |
| **Run 2 XML JTL (opt)** | Optional | Second recorded XML JTL for diffing dynamic tokens. Leave blank for single-run / same-day correlation. |
| **Transaction Map** | Optional | Checked by default when samplers exist in the open Test Plan to group generated samplers under your Transaction Controllers. |
| **Recorded JMX (opt)** | Optional | Non-correlated `.jmx` file used for Transaction Controller mapping when **Transaction Map** is unchecked. |
| **Inputs CSV (opt)** | Optional | Explicit user-input parameters CSV (merged with auto-detected form/JSON inputs). |
| **Param Mode** | Yes | `csv` (writes `data/users.csv` + `CSVDataSet`) or `udv` (writes `TestPlan` User Defined Variables only). |
| **CSV Data Path** | Conditional | Relative CSV output path inside `enhanced script/` when **Param Mode** is `csv` (default `data/users.csv`). |
| **Thread Group** | Yes | Thread Group name prefix in the generated Test Plan (default `SCR01`). |
| **Include Hosts (opt)** | Optional | Comma-separated domain, glob (`*example*`), or JMeter regex (`.*example\.com.*`) allowlist. Leave blank to include all non-excluded hosts. |
| **Exclude Hosts (opt)** | Optional | Comma-separated host override. Leave blank to use built-in analytics/CDN/telemetry exclusions from `config.default.yaml`. |
| **Exclude Methods** | Optional | Comma-separated HTTP methods to exclude (default `OPTIONS`). |
| **Output Folder** | Yes | Directory where `enhanced script/`, `log/`, `report.html`, `report.csv`, and `bundle.zip` are written. |
| **Detect same-value / daily tokens** | Optional | Detects server-sourced tokens even when identical in both runs. |
| **Load generated final.jmx directly into JMeter** | Optional | Automatically opens `enhanced script/final.jmx` inside JMeter when done. |

**Buttons:**
- **Inspect Filters**: Previews discovered hosts, kept/filtered request counts, top filter rules, and alignment status without running full generation.
- **Correlate & Load**: Runs the correlation pipeline and loads `final.jmx` into JMeter.
- **Open Output Folder**: Opens the generated output directory in your file manager.

---

## Step 3: CLI Usage

You can run the full workflow directly from the terminal without opening JMeter:

```powershell
# 1. Check whether an XML JTL has all required headers and bodies
correlateiq check path\to\run1.xml

# 2. Preview discovered hosts and filter impact
correlateiq inspect-filters --run1 path\to\run1.xml --run2 path\to\run2.xml

# 3. Correlate two runs
correlateiq run --run1 path\to\run1.xml --run2 path\to\run2.xml --out .\out

# 4. Single-run / same-day correlation (Run 2 omitted)
correlateiq run --run1 path\to\run1.xml --same-value --out .\out
```

`correlateiq run` flags:
- `--config <path>`: Custom YAML configuration overriding [`config.default.yaml`](config.default.yaml)
- `--inputs <path>`: Optional CSV of known user inputs
- `--jmx <path>` / `--recorded-jmx <path>`: Optional JMX to preserve Transaction Controller grouping
- `--auto-inputs` / `--no-auto-inputs`: Toggle automatic user-input detection
- `--same-value` / `--no-same-value`: Toggle same-value/same-day dynamic token detection

---

## Output Structure & Generated Test Plan

Each run produces:

```text
out/
├── enhanced script/
│   ├── final.jmx          # Correlated & parameterized JMeter 5.6.3 Test Plan
│   └── data/
│       └── users.csv      # Generated only when Param Mode = csv
├── log/
│   ├── run1.xml
│   └── run2.xml
├── report.html            # Human-readable summary of correlations, parameters, filters
├── report.csv
└── bundle.zip             # Packaged output archive
```

Generated Test Plans include:
- Dynamic server correlations prefixed with `dc_*` using `RegexExtractor` (`EX_*`) or `JSONPostProcessor`
- User-input parameters prefixed with `dp_*` plus `dp_filepath`, `dp_rampup`, and Thread Group controls
- HTTP `CookieManager` and `CacheManager`
- `TransactionController` (`T{nn}_{Action}`) and HTTP samplers (`{tg}_T{nn}_R{seq}_{path}`)
- `ResponseAssertion` (`AS_*`) and `ConstantTimer` (`TM_*`)

---

## Portable & Multi-Laptop Setup

If you copy or unzip the repository into another location (for example `Downloads\CorrAI-main\CorrAI-main\.venv` or `Desktop`), the JMeter plugin scans:
1. Saved preference from **Browse...**
2. Environment variable `CORRELATEIQ_BIN`
3. Current working directory, `C:\CorrAI2`, `D:\CorrAI2`, `Downloads`, `Desktop`, `OneDrive\Downloads`, `OneDrive\Desktop`, `Documents`, `OneDrive\Documents`, user home, and drive roots (matching nested `corrai` / `correlate` directories up to 3 levels deep)
4. System `PATH`

You can also browse directly to `.venv`, the project folder, or `correlateiq.exe` in **CorrelateIQ CLI** and the plugin resolves and remembers the executable automatically.

---

## Troubleshooting

- **`Pipeline stopped: Both runs contain 0 kept requests after filtering`**
  - Click **Inspect Filters** first to see the exact **Discovered hosts** and which filter rule matched.
  - Check **Include Hosts**: use exact domain (`example.com`), glob (`*example*`), or valid regex (`.*example\.com.*`) rather than invalid patterns like `*example*.com.*`, or leave **Include Hosts** blank.
- **`ReadinessMode.REJECT` during `check` or `run`**
  - Ensure your JTL was saved as **XML** (not CSV) with `responseData`, `requestHeaders`, `responseHeaders`, `samplerData`, and `url` enabled.
- **`CorrelateIQ executable not found`**
  - Make sure you created `.venv` and ran `pip install -e .` on that laptop, then click **Browse...** next to **CorrelateIQ CLI** and select `.venv\Scripts\correlateiq.exe` (or the `.venv` folder).

---

## Development & Building from Source

Run Python checks and tests:

```powershell
pip install -e ".[dev]"
pytest -v
ruff check correlateiq fixtures tests
mypy --explicit-package-bases correlateiq fixtures tests
```

Rebuild and verify [`dist/correlateiq-jmeter-plugin.jar`](dist/correlateiq-jmeter-plugin.jar) against Apache JMeter `5.6.3`:

```powershell
powershell -ExecutionPolicy Bypass -File .\jmeter-plugin\build-jar.ps1 -JMeterHome "C:\path\to\apache-jmeter-5.6.3"
powershell -ExecutionPolicy Bypass -File .\jmeter-plugin\install-to-jmeter.ps1 -JMeterHome "C:\path\to\apache-jmeter-5.6.3"
```

---

## License

Released under the [MIT License](LICENSE).
