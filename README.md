# CorrelateIQ

Offline, deterministic **Apache JMeter JTL-to-JMX** auto-correlation and parameterization plugin + CLI.

Record your JMeter XML JTL files, run **CorrelateIQ** directly from JMeter (**Tools → CorrelateIQ Auto-Correlate...**), and automatically generate a ready-to-run `final.jmx` Test Plan loaded straight into JMeter.

---

## Key Features

- **Real-Time Auto-Correlation During Recording**: Enable **Tools → CorrAI Real-Time Auto-Correlation...** (or add **Listener → CorrAI Real-Time Auto-Correlator** under **HTTP(S) Test Script Recorder**) to detect dynamic values and inject `JSONPostProcessor`, `HtmlExtractor` (CSS Selector), `BoundaryExtractor`, and `RegexExtractor` + `${dc_*}` replacements live during a single recording session.
- **Direct JMeter Plugin**: Runs right inside Apache JMeter (`5.6.x`) with scrollable UIs — no manual background service setup required.
- **Offline Dual-Run & Single-Run Modes**: Compare **Run 1** vs **Run 2** XML JTLs, or provide only **Run 1** for single-run / same-day token correlation.
- **Filter Preview (`Inspect Filters`)**: Inspect discovered hosts and filter rules before running correlation.
- **Auto-Correlation (`dc_*`)**: Automatically inserts `RegexExtractor` / `JSONPostProcessor`, HTTP `CookieManager`, `CacheManager`, `TransactionController`, `ResponseAssertion`, and `ConstantTimer`.
- **Clean Parameterization (`dp_*`)**: Supports `csv` (`enhanced script/data/users.csv` via `CSVDataSet`) or `udv` (`TestPlan` User Defined Variables).
- **Portable Auto-Discovery**: Automatically finds `.venv\Scripts\correlateiq.exe` across folders and drives (`Downloads`, `Desktop`, `OneDrive`, drive roots, or `CORRELATEIQ_BIN`).

---

## Quick Setup (3 Simple Steps)

> **Requirements:** Python `3.11+` and Apache JMeter `5.6.3` (Java 8+ runtime).

### 1. Setup the Python Engine (No activation needed)

```powershell
git clone https://github.com/sriram-Kannan-45/CorrAI.git
cd CorrAI

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

*(Linux/macOS: `python3 -m venv .venv && ./.venv/bin/python -m pip install -e .`)*

### 2. Copy the Plugin JARs into JMeter

Copy **both** JARs into your Apache JMeter `lib/ext` folder:
- [`dist/corrai-realtime-plugin.jar`](dist/corrai-realtime-plugin.jar) — **Real-Time Auto-Correlation** during HTTP(S) recording (`Tools → CorrAI Real-Time Auto-Correlation...`)
- [`dist/correlateiq-jmeter-plugin.jar`](dist/correlateiq-jmeter-plugin.jar) — **Offline JTL-to-JMX** correlation (`Tools → CorrelateIQ Auto-Correlate...`)

```powershell
Copy-Item .\dist\correlateiq-jmeter-plugin.jar "<JMETER_PATH>\lib\ext\" -Force
Copy-Item .\dist\corrai-realtime-plugin.jar "<JMETER_PATH>\lib\ext\" -Force
```

Or run this in PowerShell inside the `CorrAI` folder to **auto-find JMeter on any Windows laptop** and copy both JARs automatically:

```powershell
$d=[Environment]::GetFolderPath('Desktop'); $j=(@($env:JMETER_HOME,(Get-Command jmeter -EA 0|%{Split-Path(Split-Path $_.Source -Parent) -Parent}))+(@($HOME,$d,(Join-Path $HOME Downloads),(Join-Path $HOME Desktop),'C:\','D:\','E:\','C:\Program Files','C:\tools')|?{Test-Path $_}|%{Get-ChildItem $_ -Dir -Filter '*jmeter*' -Depth 2 -EA 0|%{$_.FullName}})|?{$_ -and (Test-Path (Join-Path $_ 'lib\ext\ApacheJMeter_core.jar'))}|Select -Unique); if(!$j){throw 'JMeter not found. Set JMETER_HOME and retry.'}; $j|%{Copy-Item 'dist\correlateiq-jmeter-plugin.jar' (Join-Path $_ 'lib\ext\correlateiq-jmeter-plugin.jar') -Force -Verbose; Copy-Item 'dist\corrai-realtime-plugin.jar' (Join-Path $_ 'lib\ext\corrai-realtime-plugin.jar') -Force -Verbose}
```

### 3. Run in Apache JMeter

#### Real-Time Auto-Correlation (One-Click During Recording)

1. Open **Apache JMeter**.
2. Open **Tools → CorrAI Real-Time Auto-Correlation...** and click **▶ Start** (defaults to proxy port `8888`, or start JMeter's own **HTTP(S) Test Script Recorder** — CorrAI auto-arms automatically).
3. Perform your workflow normally in a browser configured to proxy through JMeter (`localhost:8888`).
4. CorrAI analyzes each HTTP request/response live in real time, injects `JSONPostProcessor`, `HtmlExtractor`, `BoundaryExtractor`, or `RegexExtractor` under the source samplers, and replaces hardcoded dynamic values (`${dc_*}` / `${__time(...)}`) directly in the recorded Test Plan.
5. Click **■ Stop** when done.

#### Offline JTL Mode (Optional)

1. Open **Tools → CorrelateIQ Auto-Correlate...**.
2. Select **Run 1 XML JTL** (and **Run 2 XML JTL** if you recorded two runs; leave Run 2 blank for same-day/single-run).
3. *(Optional)* Click **Inspect Filters** to verify discovered hosts.
4. Choose **Param Mode** (`csv` or `udv`) and **Output Folder**, then click **Correlate & Load**.

CorrelateIQ writes the outputs and loads `enhanced script/final.jmx` directly into JMeter.

---

## Recording XML JTL Files in JMeter

CorrelateIQ reads **XML JTL** files with request/response headers and bodies enabled (`jmeter.save.saveservice.*`):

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

## Optional CLI Usage

You can also run CorrelateIQ directly from a terminal (using `.venv\Scripts\correlateiq.exe` or `correlateiq` when in PATH):

```powershell
# Validate XML JTL readiness
.\.venv\Scripts\correlateiq.exe check path\to\run1.xml

# Preview discovered hosts & filters
.\.venv\Scripts\correlateiq.exe inspect-filters --run1 path\to\run1.xml --run2 path\to\run2.xml

# Run dual-run correlation
.\.venv\Scripts\correlateiq.exe run --run1 path\to\run1.xml --run2 path\to\run2.xml --out .\out

# Run single-run / same-day correlation
.\.venv\Scripts\correlateiq.exe run --run1 path\to\run1.xml --same-value --out .\out
```

---

## Output Files

```text
out/
├── enhanced script/
│   ├── final.jmx          # Correlated & parameterized JMeter Test Plan
│   └── data/
│       └── users.csv      # Generated when Param Mode is csv
├── log/
│   ├── run1.xml
│   └── run2.xml
├── report.html            # Correlation, parameter & filter report
├── report.csv
└── bundle.zip
```

---

## Quick Troubleshooting

- **`0 kept requests after filtering`**: Click **Inspect Filters** first to see discovered hosts, then enter a valid domain/glob/regex in **Include Hosts** (for example `example.com`, `*example*`, or `.*example\.com.*`) or leave it blank.
- **`ReadinessMode.REJECT`**: Ensure JTL files are saved as **XML** (not CSV) with `responseData`, `requestHeaders`, `responseHeaders`, `samplerData`, and `url` enabled.
- **`CorrelateIQ CLI not found`**: Make sure Step 1 finished cleanly (`pip install -e .`), or click **Browse...** next to **CorrelateIQ CLI** and select `.venv\Scripts\correlateiq.exe` (or the `.venv` folder).

---

## Build & Test (Developers)

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -v
powershell -ExecutionPolicy Bypass -File .\jmeter-plugin\build-jar.ps1 -JMeterHome "C:\path\to\apache-jmeter-5.6.3"
```

---

## License

Released under the [MIT License](LICENSE).
