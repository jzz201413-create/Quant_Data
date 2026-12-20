# Quant_Data

**A-share Quantitative Data Infrastructure**  
**Version:** 1.0.0 — Stable Release  
**Language:** Python 3.12  
**License:** MIT

Quant_Data is a modular data infrastructure application for Chinese A-share quantitative research. It provides a controlled workflow for market-data acquisition, provider management, validation, cleaning, data transformation, output registration, and Qlib-compatible export.

The project is focused on the data engineering layer. It does not provide investment recommendations or claim that any exported dataset or strategy is profitable.

## Core capabilities

- **Market data acquisition:** collect A-share daily market data through AKShare-backed providers.
- **Provider abstraction:** separate market, security-universe, trading-calendar, and metadata interfaces from their concrete data-source implementations.
- **Data quality control:** validate input data, trading-calendar coverage, security identifiers, adjustment layers, and pipeline artifacts.
- **Adjustment layers:** maintain Raw (unadjusted), QFQ (forward-adjusted), and HFQ (backward-adjusted) data separately.
- **Stock universe management:** support the current A-share universe, predefined index universes, historical HS300 constituent union, and user-defined universes.
- **Pipeline orchestration:** coordinate pipeline stages, execution state, resource locks, checkpoints, recovery, and run history.
- **Source management:** register and manage data-source configurations and runtime policies.
- **Output management:** register output datasets, track metadata and fingerprints, and support CSV, Parquet, and Qlib-oriented outputs.
- **Artifact lineage:** maintain artifact metadata, versions, and lineage relationships.
- **Local dashboard:** provide a browser-based interface for monitoring and operating supported workflows.
- **Desktop launcher:** provide a Windows launcher that starts the local dashboard and manages the lifecycle of its backend process.

## Architecture

```text
                    Quant_Data
                         |
        +----------------+----------------+
        |                |                |
   Providers        Management        Dashboard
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

The architecture separates provider interfaces, data-processing components, orchestration, management services, and user interfaces. This allows individual components to be tested independently while retaining a coordinated end-to-end workflow.

## Repository layout

```text
Quant_Data/
├── providers/             # Provider interfaces, registry and AKShare adapters
├── source_management/     # Data-source registration and runtime management
├── output_management/    # Output target adapters and dataset registry
├── execution/              # State machine, locks, checkpoints and recovery
├── dashboard/              # Local FastAPI dashboard and static frontend
├── tests/                  # Automated test suite
├── Config/                 # Local runtime configuration/state (not committed)
├── Data/                   # Local market data and Qlib outputs (not committed)
├── Database/               # Local DuckDB database (not committed)
├── Exports/                # Generated datasets (not committed)
├── Logs/                   # Runtime logs and browser profile (not committed)
├── Artifact_Registry/      # Local artifact metadata and lineage state
├── pipeline_runs/          # Pipeline run records and lock files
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

## Requirements

- Windows 10/11 is the primary desktop target.
- Python 3.12 is recommended.
- Internet access is required for live data collection through AKShare.
- Core dependencies are listed in `requirements.txt`.
- Test dependencies are listed in `requirements-dev.txt`.

## Installation

Open PowerShell in the repository directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
```

For runtime-only use, install `requirements.txt` instead:

```powershell
python -m pip install -r requirements.txt
```

## Running the application

### Run the data pipeline

```powershell
python pipeline.py
```

The pipeline is interactive in supported modes and may request a stock universe, date range, adjustment layer, or operation. Review the selected universe and date range before starting a collection or transformation job.

### Run individual components

```powershell
python collector.py
python trading_calendar_collector.py
python validator.py
python cleaner.py
python qlib_converter.py
python universe.py
```

Some components are interactive entry points. Their exact options are presented by the program at runtime.

### Start the local dashboard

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

### Build the Windows desktop executable

The repository includes a PyInstaller build script and launcher. With the project virtual environment active:

```powershell
.\build_launcher.ps1
```

The build script produces the desktop executable under `dist/`. Build output and executable binaries are excluded from Git; distribute them separately as release assets when needed.

## Configuration and storage

`config.py` defines the project root and default storage layout. `config.toml` contains the project-level defaults and can be edited for local use. The environment variable `QUANT_DATA_ROOT` can override the project root; the legacy `ASHARE_QUANT_ROOT` variable is also supported.

The default data model separates adjustment layers:

| Layer | Meaning | Typical location |
|---|---|---|
| Raw | Unadjusted market prices | `Data/Raw/Stock_Daily/` |
| QFQ | Forward-adjusted prices | `Data/QFQ/Stock_Daily/` |
| HFQ | Backward-adjusted prices | `Data/HFQ/Stock_Daily/` |

The project uses Parquet for market-data files and DuckDB for local structured metadata and ingestion records. Qlib-compatible exports are generated separately from the source data.

### Historical HS300 universe input

The historical HS300 constituent-union mode requires a weekly constituent snapshot CSV at:

```text
data/Metadata/hs300_constituents_weekly.csv
```

This file is retained by the repository ignore rules as a reference input. If it is absent in a fresh checkout, place a valid file at that path before selecting the historical HS300 mode. The CSV must contain a `code` column; `code_name` and `queryDate` are optional fields used by supported workflows.

Weekly snapshots represent observed membership. They should not be interpreted as exact official constituent-change dates unless the source data establishes those dates.

## Testing

Run the full automated test suite from the repository root:

```powershell
python -m pytest -q
```

Install `requirements-dev.txt` before running tests in a fresh environment. Tests should be run from the project root so imports and relative paths resolve consistently.

## Versioning and release

This repository is prepared for the `v1.0.0` stable baseline. To create a local Git tag after committing the release contents:

```powershell
git tag -a v1.0.0 -m "Quant_Data v1.0.0 Stable Release"
git push origin v1.0.0
```

## Data-source attribution

Market data is obtained through AKShare and its upstream data providers. Availability, field definitions, historical coverage, and update timing depend on the upstream sources and interfaces. Users should independently verify data suitability for their research.

## License

This project is released under the MIT License. See [LICENSE](LICENSE).
