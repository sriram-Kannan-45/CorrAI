# CorrAI (CorrelateIQ)

Deterministic **Apache JMeter Real-Time & CLI Auto-Correlation** engine and production JMeter plugin.

Record normally through JMeter's **HTTP(S) Test Script Recorder**—CorrAI automatically runs in the background to correlate dynamic values (`JSONPostProcessor`, `HtmlExtractor`, `BoundaryExtractor`, `RegexExtractor` + `${dc_*}`), filter static/third-party noise, parameterize credentials/host defaults, and apply `SCR01` / `SCR01_T01` / `SCR01_T01_R01` naming.

---

## Project Structure

```text
CorrAI2/
├── correlateiq/          # Core correlation, filtering, naming, extractor & live-worker engine
├── realtime-plugin/      # Apache JMeter 5.6.x Java plugin source & build/install scripts
├── dist/
│   └── corrai-realtime-plugin.jar  # Single production JMeter plugin JAR
├── tests/                # Python unit & live-worker integration tests
├── fixtures/             # Deterministic test JTL generator
├── config.default.yaml   # Default filters, naming, correlation & runtime settings
├── pyproject.toml
├── Makefile
└── README.md
```

---

## Key Features

- **Real-Time Auto-Correlation During Recording**: Arms automatically on JMeter startup and starts/stops cleanly with **HTTP(S) Test Script Recorder** (no **Tools** menu clutter).
- **Deduplicated & Noise-Free**: Tracks already-correlated `(var_name, value)` pairs in dictionaries so echoed tokens never correlate twice, skips simple 1–3 digit numbers (`1`, `10`, `100`, `0001`), and filters images/CSS/JS/third-party trackers.
- **Clean Parameterization (`dp_*`) & Naming (`SCR01`)**: Applies `SCR01` / `SCR01_T01` / `SCR01_T01_R01` naming, `CSVDataSet` (`data/users.csv`) or `udv` inputs, and `HTTP Request Defaults`, setting `${SCR01_thread}` / `${dp_rampup}` / `${SCR01_iteration}` only once inside `ThreadGroup` after recording stops.
- **Standalone CLI & Python Engine**: Includes `correlateiq` CLI commands (`check`, `inspect-filters`, `run`, `live-worker`) for XML JTL-to-JMX correlation.

---

## Quick Setup

> **Requirements:** Python `3.11+` and Apache JMeter `5.6.3` (Java 8+ runtime).

### 1. Setup the Python Engine

```powershell
git clone https://github.com/sriram-Kannan-45/CorrAI.git
cd CorrAI

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

*(Linux/macOS: `python3 -m venv .venv && ./.venv/bin/python -m pip install -e .`)*

### 2. Install the Production JMeter Plugin JAR

Copy [`dist/corrai-realtime-plugin.jar`](dist/corrai-realtime-plugin.jar) into your Apache JMeter `lib\ext` folder:

```powershell
Copy-Item .\dist\corrai-realtime-plugin.jar "<JMETER_PATH>\lib\ext\" -Force
```

Or run the included installer script:

```powershell
powershell -ExecutionPolicy Bypass -File .\realtime-plugin\install-to-jmeter.ps1 -JMeterHome "C:\Users\user\apache-jmeter-5.6.3"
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
4. Click **Stop** on JMeter's Recorder when finished — CorrAI sweeps any residual static assets, adds `Test Plan` User Defined Variables & `HTTP Request Defaults`, sets `${SCR01_thread}`, `${dp_rampup}`, and `${SCR01_iteration}` **only once inside `ThreadGroup`** (never inside HTTP Samplers, and only after recording stops so JMeter `ValueReplacer` never alters URLs), and cleanly shuts down the session. Already-correlated `(var_name, value)` pairs are cached so repeated occurrences are never correlated twice.

## Quick Troubleshooting

- **`0 kept requests after filtering`**: Check [config.default.yaml](config.default.yaml) or open the listener **Settings** and verify **Include Hosts** / **Exclude Hosts** filters.
- **`ReadinessMode.REJECT` (CLI `run` mode)**: Ensure JTL files are saved as **XML** (not CSV) with `responseData`, `requestHeaders`, `responseHeaders`, `samplerData`, and `url` enabled.
- **`correlateiq CLI not found`**: Make sure Step 1 finished cleanly (`pip install -e .`), or select `.venv\Scripts\correlateiq.exe` in the listener **Settings** window.

---

## Build & Test (Developers)

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -v
powershell -ExecutionPolicy Bypass -File .\realtime-plugin\build-jar.ps1 -JMeterHome "C:\Users\user\apache-jmeter-5.6.3"
powershell -ExecutionPolicy Bypass -File .\realtime-plugin\install-to-jmeter.ps1 -JMeterHome "C:\Users\user\apache-jmeter-5.6.3"
```

---

## License

Released under the [MIT License](LICENSE).
