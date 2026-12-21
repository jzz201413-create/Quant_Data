# Quant_Data

**Open-Source Data Infrastructure for Quantitative Research**

[![Version](https://img.shields.io/badge/version-1.0.0-blue.svg)](https://github.com/jzz201413-create/Quant_Data)
[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![GitHub Discussions](https://img.shields.io/github/discussions/jzz201413-create/Quant_Data)](https://github.com/jzz201413-create/Quant_Data/discussions)
[![GitHub Issues](https://img.shields.io/github/issues/jzz201413-create/Quant_Data)](https://github.com/jzz201413-create/Quant_Data/issues)

**Quant_Data** is a modular data infrastructure application designed for quantitative research, initially focusing on the Chinese A-share market.

It provides a controlled and extensible workflow for market-data acquisition, provider management, data validation, cleaning, transformation, artifact registration, and Qlib-compatible export.

Rather than treating data processing as a collection of disconnected scripts, Quant_Data aims to organize the data engineering workflow into a modular, traceable, and manageable system.

The project focuses on the data engineering layer. It does not provide investment recommendations or claim that any exported dataset or strategy is profitable.

---

## Community & Feedback

**Help shape the future of Quant_Data.**

Quant_Data is an open-source project, and community feedback is welcome.

Whether you discover a bug, need a new feature, have an architectural suggestion, or simply want to discuss quantitative data infrastructure, your feedback is valuable.

| Community Channel | Purpose |
|---|---|
| [💡 Feature Requests](https://github.com/jzz201413-create/Quant_Data/discussions/categories/feature-requests) | Suggest new features and capabilities |
| [🔧 Improvements](https://github.com/jzz201413-create/Quant_Data/discussions/categories/improvements) | Suggest architectural, performance, and usability improvements |
| [❓ Q&A](https://github.com/jzz201413-create/Quant_Data/discussions/categories/q-a) | Ask questions about installation, configuration, and usage |
| [💬 General Discussions](https://github.com/jzz201413-create/Quant_Data/discussions/categories/general) | Discuss ideas and share experiences |
| [📢 Announcements](https://github.com/jzz201413-create/Quant_Data/discussions/categories/announcements) | Follow project announcements and releases |
| [🐛 Report a Bug](https://github.com/jzz201413-create/Quant_Data/issues/new?template=bug_report.md) | Report bugs and unexpected behavior |
| [📝 Feature Request Issue](https://github.com/jzz201413-create/Quant_Data/issues/new?template=feature_request.md) | Submit a formal feature request |

You can also participate by:
- Starring the repository.
- Reporting reproducible bugs.
- Contributing code through Pull Requests.
- Improving documentation.
- Sharing your experience using Quant_Data.

**Your feedback helps determine the future development direction of this project.**

---

## Core Capabilities

### 1. Market Data Acquisition
Collect Chinese A-share daily market data through AKShare-backed providers.

### 2. Provider Abstraction
Separate market data, security universe, trading calendar, and metadata interfaces from their concrete data-source implementations.

### 3. Data Quality Control
Validate input data, trading-calendar coverage, security identifiers, adjustment layers, and pipeline artifacts.

### 4. Adjustment Layers
Maintain three independent data layers:

- **Raw:** Unadjusted market prices.
- **QFQ:** Forward-adjusted prices.
- **HFQ:** Backward-adjusted prices.

### 5. Stock Universe Management
Support:
- Current A-share universe.
- Predefined index universes.
- Historical HS300 constituent union.
- User-defined stock universes.

### 6. Pipeline Orchestration
Coordinate pipeline stages and execution workflows through:
- Execution state management.
- Resource locks.
- Checkpoints.
- Recovery mechanisms.
- Run history.

### 7. Source Management
Register and manage data-source configurations and runtime policies.

### 8. Output Management
Register output datasets, track metadata and fingerprints, and support CSV, Parquet, and Qlib-oriented outputs.

### 9. Artifact Lineage
Maintain artifact metadata, versions, and lineage relationships.

### 10. Local Dashboard
Provide a browser-based interface for monitoring and operating supported workflows.

### 11. Desktop Launcher
Provide a Windows launcher that starts the local dashboard and manages the lifecycle of its backend process.

---

## Architecture

Quant_Data separates data providers, processing components, orchestration, management services, and user interfaces.

```text
                         Quant_Data
                              |
             +----------------+----------------+
             |                |                |
          Providers       Management        Dashboard
             |                |                |
       +-----+------+    +----+------+    +-----+------+
       | Market     |    | Sources   |    | Local UI   |
       | Universe   |    | Outputs   |    | Job APIs   |
       | Calendar   |    | Artifacts |    +------------+
       | Metadata   |    +-----------+
       +-----+------+
             |
             v
      Collection / Data Access
             |
             v
      Validation and Cleaning
             |
             v
      Pipeline Orchestration
      (state machine, locks, checkpoints,
       recovery and run registry)
             |
             v
      Data Layers and Export Adapters
             |
        +----+---------+
        |              |
     Parquet / CSV   Qlib-compatible
                     export
```

The modular architecture allows individual components to be tested independently while retaining a coordinated end-to-end workflow.

---

## Repository Layout

```text
Quant_Data/
├── providers/             # Provider interfaces, registry and AKShare adapters
├── source_management/     # Data-source registration and runtime management
├── output_management/     # Output target adapters and dataset registry
├── execution/             # State machine, locks, checkpoints and recovery
├── dashboard/             # Local FastAPI dashboard and static frontend
├── tests/                 # Automated test suite
├── Config/                # Local runtime configuration/state (not committed)
├── Data/                  # Local market data and Qlib outputs (not committed)
├── Database/              # Local DuckDB database (not committed)
├── Exports/               # Generated datasets (not committed)
├── Logs/                  # Runtime logs and browser profile (not committed)
├── Artifact_Registry/      # Local artifact metadata and lineage state
├── pipeline_runs/         # Pipeline run records and lock files
├── collector.py            # Market-data collection
├── validator.py            # Data validation
├── cleaner.py              # Data cleaning
├── trading_calendar_collector.py
├── universe.py             # Stock-universe construction
├── universe_management.py  # Universe management workflows
├── qlib_converter.py       # Qlib-compatible data conversion
├── qlib_config_exporter.py # Qlib configuration export helpers
├── pipeline.py             # Main pipeline entry point
├── pipeline_registry.py    # Pipeline manifests and reuse checks
├── database.py             # DuckDB access and initialization
├── config.py               # Central path and application configuration
├── launcher.py             # Desktop launcher
├── run_dashboard.py        # Dashboard entry point
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

Some runtime directories are created automatically. Their contents are intentionally excluded from version control because they are machine-specific, mutable, potentially large, or reproducible from source data.

---

## Requirements

- Windows 10/11 is the primary desktop target.
- Python 3.12 is recommended.
- Internet access is required for live data collection through AKShare.
- Core dependencies are listed in `requirements.txt`.
- Test dependencies are listed in `requirements-dev.txt`.

---

## Installation

Open PowerShell in the repository directory.

### 1. Create a Virtual Environment

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Upgrade pip

```powershell
python -m pip install --upgrade pip
```

### 3. Install Dependencies

For development and testing:

```powershell
python -m pip install -r requirements-dev.txt
```

For runtime-only use:

```powershell
python -m pip install -r requirements.txt
```

---

## Running the Application

### Run the Data Pipeline

```powershell
python pipeline.py
```

The pipeline is interactive in supported modes and may request a stock universe, date range, adjustment layer, or operation.

Review the selected universe and date range before starting a collection or transformation job.

### Run Individual Components

```powershell
python collector.py
python trading_calendar_collector.py
python validator.py
python cleaner.py
python qlib_converter.py
python universe.py
```

Some components are interactive entry points. Their exact options are presented by the program at runtime.

### Start the Local Dashboard

```powershell
python run_dashboard.py
```

By default, the dashboard is available at:

```text
http://127.0.0.1:8765/
```

Health endpoint:

```text
http://127.0.0.1:8765/api/health
```

### Build the Windows Desktop Executable

The repository includes a PyInstaller build script and launcher.

With the project virtual environment active:

```powershell
.\build_launcher.ps1
```

The build script produces the desktop executable under `dist/`.

Build output and executable binaries are excluded from Git; distribute them separately as release assets when needed.

---

## Configuration and Storage

`config.py` defines the project root and default storage layout.

`config.toml` contains the project-level defaults and can be edited for local use.

The environment variable `QUANT_DATA_ROOT` can override the project root; the legacy `ASHARE_QUANT_ROOT` variable is also supported.

### Data Adjustment Layers

| Layer | Meaning | Typical Location |
|---|---|---|
| Raw | Unadjusted market prices | `Data/Raw/Stock_Daily/` |
| QFQ | Forward-adjusted prices | `Data/QFQ/Stock_Daily/` |
| HFQ | Backward-adjusted prices | `Data/HFQ/Stock_Daily/` |

The project uses:
- **Parquet** for market-data files.
- **DuckDB** for local structured metadata and ingestion records.

Qlib-compatible exports are generated separately from the source data.

### Historical HS300 Universe Input

The historical HS300 constituent-union mode requires a weekly constituent snapshot CSV at:

```text
data/Metadata/hs300_constituents_weekly.csv
```

This file is retained by the repository ignore rules as a reference input.

If it is absent in a fresh checkout, place a valid file at that path before selecting the historical HS300 mode.

The CSV must contain a `code` column; `code_name` and `queryDate` are optional fields used by supported workflows.

Weekly snapshots represent observed membership. They should not be interpreted as exact official constituent-change dates unless the source data establishes those dates.

---

## Testing

Run the full automated test suite from the repository root:

```powershell
python -m pytest -q
```

Install `requirements-dev.txt` before running tests in a fresh checkout.

Tests should be run from the project root so imports and relative paths resolve consistently.

---

## Versioning and Release

The project is prepared for the `v1.0.0` stable baseline.

To create a local Git tag after committing the release contents:

```powershell
git tag -a v1.0.0 -m "Quant_Data v1.0.0 Stable Release"
git push origin v1.0.0
```

---

## Data-Source Attribution

Market data is obtained through AKShare and its upstream data providers.

Availability, field definitions, historical coverage, and update timing depend on the upstream sources and interfaces.

Users should independently verify data suitability for their research.

---

## License

Quant_Data is released under the MIT License.

See [LICENSE](LICENSE).

---

**Build the infrastructure behind quantitative research.**

If you find this project useful, consider giving it a ⭐ on GitHub.

[Explore Quant_Data](https://github.com/jzz201413-create/Quant_Data) · [Join Discussions](https://github.com/jzz201413-create/Quant_Data/discussions) · [Report Issues](https://github.com/jzz201413-create/Quant_Data/issues)
