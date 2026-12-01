# CorrelateIQ

Offline, deterministic **Apache JMeter JTL-to-JMX** auto-correlation and parameterization engine, shipped as an Apache JMeter Tools plugin (`dist/correlateiq-jmeter-plugin.jar`) and Python CLI (`correlateiq`).

CorrelateIQ compares two XML JTL recordings (or a single Run 1 recording for same-day dynamic tokens), rebuilds full HTTP requests/responses, detects dynamic server-sourced values (`dc_*`) and user inputs (`dp_*`), inserts Regex / JSON extractors, Cookie & Cache managers, Transaction Controllers, Response Assertions, and Constant Timers, and loads the generated `final.jmx` directly inside JMeter.

## Features

- **100% Offline & Deterministic**: Zero cloud calls or LLMs required.
- **Native JMeter Tools Plugin**: Open **Tools → CorrelateIQ Auto-Correlate...** directly inside Apache JMeter (`5.6.x`) with a resizable, scrollable UI (`Configuration & Filters` + `Execution Log`) and one-click loading into your active Test Plan.
- **Dual-Run & Single-Run Modes**: Compare Run 1 vs Run 2 XML JTLs, or provide only Run 1 when working with single/same-day dynamic tokens (`--same-value` / same-value detection).
- **Smart Traffic Filtering & Inspection**: Preconfigured analytics/CDN/browser telemetry exclusions (`config.default.yaml`) plus **Inspect Filters** (`inspect-filters`) to preview discovered hosts and rule hits before running.
- **Clean Parameterization**: Mutually exclusive `csv` (`enhanced script/data/users.csv` via `CSVDataSet`) or `udv` (`TestPlan` User Defined Variables) modes.
- **Structured Outputs**: Writes `enhanced script/final.jmx`, `enhanced script/data/users.csv` (in `csv` mode), `log/run1.xml`, `log/run2.xml`, `report.html`, `report.csv`, and `bundle.zip`.

---

## Requirements

- **Python**: `3.11+`
- **Apache JMeter**: `5.6.3` (or `5.6.x`)
- **Java JDK**: Java 8+ runtime (only JDK 8+ needed if rebuilding `correlateiq-jmeter-plugin.jar`; compiles with `--release 8`)

---

## Quick Start

### 1. Install the Python CLI Engine

```powershell
git clone https://github.com/sriram-Kannan-45/CorrAI.git
cd CorrAI

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
```

*(On Linux/macOS: `source .venv/bin/activate && pip install -e .`)*

### 2. Install the JMeter Plugin JAR

Copy the prebuilt plugin JAR [`dist/correlateiq-jmeter-plugin.jar`](dist/correlateiq-jmeter-plugin.jar) into your Apache JMeter `lib/ext` folder:

```powershell
Copy-Item .\dist\correlateiq-jmeter-plugin.jar "$env:JMETER_HOME\lib\ext\"
```

Or on Windows using the helper script (defaults to `C:\Users\user\apache-jmeter-5.6.3`, pass `-JMeterHome` to override):

```powershell
powershell -ExecutionPolicy Bypass -File .\jmeter-plugin\install-to-jmeter.ps1 -JMeterHome "C:\path\to\apache-jmeter-5.6.3"
```

Restart JMeter, then click **Tools → CorrelateIQ Auto-Correlate...**.

> **Portable / Multi-Laptop Note:** Even if you move the project folder to another machine (for example inside `Downloads`, `Desktop`, or another drive), the plugin automatically scans common locations (including nested folders containing `.venv\Scripts\correlateiq.exe`), or lets you select `correlateiq.exe` / `.venv` once via **Browse...** and remembers it in JMeter preferences.

---

## Recording JMeter JTLs for Correlation

CorrelateIQ requires **XML JTL** files containing request/response headers and bodies (`ReadinessMode.FULL`):

```properties
jmeter.save.saveservice.output_format=xml
jmeter.save.saveservice.response_data=true
jmeter.save.saveservice.samplerData=true
jmeter.save.saveservice.requestHeaders=true
jmeter.save.saveservice.responseHeaders=true
jmeter.save.saveservice.url=true
jmeter.save.saveservice.subresults=true
```

---

## CLI Usage

```powershell
# 1. Validate XML JTL readiness
correlateiq check path\to\run1.xml

# 2. Preview discovered hosts and filter impact
correlateiq inspect-filters --run1 path\to\run1.xml --run2 path\to\run2.xml

# 3. Run full correlation & parameterization pipeline
correlateiq run --run1 path\to\run1.xml --run2 path\to\run2.xml --out .\out

# 4. Single-run / same-day correlation mode (Run 2 omitted)
correlateiq run --run1 path\to\run1.xml --same-value --out .\out
```

Additional `correlateiq run` options:
- `--config <path>`: Custom YAML configuration overriding `config.default.yaml`
- `--inputs <path>`: Optional inputs CSV for known user parameters
- `--jmx <path>` / `--recorded-jmx <path>`: Optional non-correlated JMX used to map requests into Transaction Controllers
- `--auto-inputs` / `--no-auto-inputs`: Auto-detect user form/JSON inputs
- `--same-value` / `--no-same-value`: Detect server-sourced dynamic tokens identical across runs

---

## Output Directory Layout

Each run produces:

```text
out/
├── enhanced script/
│   ├── final.jmx          # Correlated & parameterized JMeter Test Plan
│   └── data/
│       └── users.csv      # Generated when Param Mode is csv
├── log/
│   ├── run1.xml
│   └── run2.xml
├── report.html            # Human-readable correlation & alignment report
├── report.csv
└── bundle.zip
```

---

## Development & Building from Source

Install development dependencies and run all Python checks:

```powershell
pip install -e ".[dev]"
pytest -v
ruff check correlateiq fixtures tests
mypy --explicit-package-bases correlateiq fixtures tests
```

Rebuild and verify the JMeter plugin JAR against Apache JMeter:

```powershell
powershell -ExecutionPolicy Bypass -File .\jmeter-plugin\build-jar.ps1 -JMeterHome "C:\path\to\apache-jmeter-5.6.3"
powershell -ExecutionPolicy Bypass -File .\jmeter-plugin\install-to-jmeter.ps1 -JMeterHome "C:\path\to\apache-jmeter-5.6.3"
```

---

## License

Released under the [MIT License](LICENSE).
