# CorrelateIQ

Offline, deterministic **Apache JMeter JTL-to-JMX** auto-correlation and parameterization plugin + CLI.

Record your JMeter XML JTL files, run **CorrelateIQ** directly from JMeter (**Tools → CorrelateIQ Auto-Correlate...**), and automatically generate a ready-to-run `final.jmx` Test Plan loaded straight into JMeter.

---

## Key Features

- **Real-Time Auto-Correlation During Recording**: Starts automatically in the background whenever JMeter's **HTTP(S) Test Script Recorder** starts/stops (no **Tools** menu clutter required; optional **Listener → CorrAI Real-Time Auto-Correlator** opens live controls if desired) to detect genuinely dynamic values (`>= 4` chars, ignoring simple 1–3 digit numbers) and inject `JSONPostProcessor`, `HtmlExtractor` (CSS Selector), `BoundaryExtractor`, and `RegexExtractor` + `${dc_*}` replacements live during recording.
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

### 2. Copy the Plugin JAR into JMeter

Copy [`dist/corrai-realtime-plugin.jar`](dist/corrai-realtime-plugin.jar) into your Apache JMeter `lib/ext` folder (**no** extra Tools-menu JAR needed for Real-Time Auto-Correlation):
- [`dist/corrai-realtime-plugin.jar`](dist/corrai-realtime-plugin.jar) — **Real-Time Auto-Correlation** during HTTP(S) recording (auto-armed in the background)
- *(Optional offline JTL-to-JMX mode)* [`dist/correlateiq-jmeter-plugin.jar`](dist/correlateiq-jmeter-plugin.jar) — **Offline JTL-to-JMX** correlation (`Tools → CorrelateIQ Auto-Correlate...`)

```powershell
Copy-Item .\dist\corrai-realtime-plugin.jar "<JMETER_PATH>\lib\ext\" -Force
```

Or run this in PowerShell inside the `CorrAI` folder to **auto-find JMeter on any Windows laptop** and copy `corrai-realtime-plugin.jar` automatically:

```powershell
$d=[Environment]::GetFolderPath('Desktop'); $j=(@($env:JMETER_HOME,(Get-Command jmeter -EA 0|%{Split-Path(Split-Path $_.Source -Parent) -Parent}))+(@($HOME,$d,(Join-Path $HOME Downloads),(Join-Path $HOME Desktop),'C:\','D:\','E:\','C:\Program Files','C:\tools')|?{Test-Path $_}|%{Get-ChildItem $_ -Dir -Filter '*jmeter*' -Depth 2 -EA 0|%{$_.FullName}})|?{$_ -and (Test-Path (Join-Path $_ 'lib\ext\ApacheJMeter_core.jar'))}|Select -Unique); if(!$j){throw 'JMeter not found. Set JMETER_HOME and retry.'}; $j|%{Copy-Item 'dist\corrai-realtime-plugin.jar' (Join-Path $_ 'lib\ext\corrai-realtime-plugin.jar') -Force -Verbose}
```

### 3. Run in Apache JMeter

#### Real-Time Auto-Correlation, Parameterization & Naming (Automatic During Recording)

1. Open **Apache JMeter** and create your **Thread Group**, **Transaction Controller**s for each flow, and **HTTP(S) Test Script Recorder** normally.
2. Click **Start** on JMeter's **HTTP(S) Test Script Recorder**:
   - CorrAI starts automatically in the background (completely hidden, so your HTTP Samplers and JMeter **Recorder: Transactions Control** popup remain unobstructed).
   - *(Optional)* Add/select **CorrAI Real-Time Auto-Correlator** under **HTTP(S) Test Script Recorder** → **Open CorrAI Live Window...** → **Settings** anytime to customize `Script Prefix` (default `SCR01`), `Tx Pattern` (`{tg}_T{nn}`), `Sampler Pattern` (`{tg}_T{nn}_R{seq}`), `Param Mode` (`csv`/`udv`), or host filters.
3. Record each flow across your Transaction Controllers normally (`localhost:8888`). CorrAI continuously:
   - Injects `JSONPostProcessor`, `HtmlExtractor`, `BoundaryExtractor`, or `RegexExtractor` (`EX_dc_*`) and replaces truly dynamic values (`${dc_*}`, `${__time(...)}`) — skipping simple 1–3 digit values (`1`, `10`, `100`, etc.) and unverified static strings.
   - Renames elements cleanly (`SCR01`, `SCR01_T01`, `SCR01_T01_R01`) and filters out images (`.jpg`, `.png`, `.gif`, `.svg`, `.webp`), styles/scripts (`.css`, `.js`), fonts, and third-party analytics noise.
   - Writes user-input variables (`${dp_*}`) to `data/users.csv` via `CSVDataSet` (or UDVs on stop).
4. Click **Stop** on JMeter's Recorder when finished — CorrAI sweeps any residual static assets, adds `Test Plan` endpoint User Defined Variables (`dp_host`, `dp_port`, `dp_protocol`, `dp_filepath`) & `HTTP Request Defaults` (without adding `dp_rampup` / `*_thread` / `*_iteration` variables), and cleanly shuts down the session.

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
