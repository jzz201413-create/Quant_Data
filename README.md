# Quant_Data

**Version: v1.1.0**
**Open-Source Quantitative Data Infrastructure** **Python 3.12 · Rust ·
PyO3 · DuckDB · Parquet** **License: MIT**

[![Version](https://img.shields.io/badge/version-1.1.0-blue.svg)](https://github.com/jzz201413-create/Quant_Data)
[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![Rust](https://img.shields.io/badge/Rust-Core-orange.svg)](https://www.rust-lang.org/)
[![License:
MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![GitHub
Discussions](https://img.shields.io/github/discussions/jzz201413-create/Quant_Data)](https://github.com/jzz201413-create/Quant_Data/discussions)
[![GitHub
Issues](https://img.shields.io/github/issues/jzz201413-create/Quant_Data)](https://github.com/jzz201413-create/Quant_Data/issues)

Quant_Data is an open-source quantitative data infrastructure project
designed initially for Chinese A-share quantitative research.

It combines Python's flexible data ecosystem with Rust's performance,
type safety, and memory safety to build a modular and extensible data
engineering platform.

The project aims to provide a unified workflow for market-data
acquisition, provider management, data validation, cleaning,
transformation, artifact registration, and delivery to quantitative
research frameworks such as Qlib.

Rather than treating data processing as a collection of disconnected
scripts, Quant_Data aims to organize the entire data engineering
workflow into a modular, traceable, and manageable system.

The project focuses on quantitative data infrastructure. It does not
provide investment recommendations or guarantee the profitability of any
dataset or strategy.

------------------------------------------------------------------------

## Installation

- [简体中文安装指南](INSTALL.zh-CN.md)
- [English Installation Guide (Windows)](INSTALL.en.md)
- [Linux Installation / Linux 安装指南](INSTALL.linux.md)

## Community & Feedback

**Help shape the future of Quant_Data.**

Quant_Data is an open-source project, and community participation is
welcome.

Whether you discover a bug, need a new feature, have an architectural
suggestion, or simply want to discuss quantitative data infrastructure,
your feedback is valuable.

  ------------------------------------------------------------------------------------------------------------------------------------------
  Community Channel                                                                                      Purpose
  ------------------------------------------------------------------------------------------------------ -----------------------------------
  [Feature                                                                                               Suggest new features and
  Requests](https://github.com/jzz201413-create/Quant_Data/discussions/categories/feature-requests)      capabilities

  [Improvements](https://github.com/jzz201413-create/Quant_Data/discussions/categories/improvements)     Suggest architectural, performance,
                                                                                                         and usability improvements

  [Q&A](https://github.com/jzz201413-create/Quant_Data/discussions/categories/q-a)                       Ask questions about installation,
                                                                                                         configuration, and usage

  [General Discussions](https://github.com/jzz201413-create/Quant_Data/discussions/categories/general)   Discuss ideas and share experiences

  [Announcements](https://github.com/jzz201413-create/Quant_Data/discussions/categories/announcements)   Follow project announcements and
                                                                                                         releases

  [Report a Bug](https://github.com/jzz201413-create/Quant_Data/issues/new?template=bug_report.md)       Report bugs and unexpected behavior

[Feature Request                                                                                       Submit a formal feature request
  Issue](https://github.com/jzz201413-create/Quant_Data/issues/new?template=feature_request.md)
  ------------------------------------------------------------------------------------------------------------------------------------------

You can also participate by:

- Starring the repository.
- Reporting reproducible bugs.
- Contributing code through Pull Requests.
- Improving documentation.
- Sharing your experience using the project.

**Your feedback helps determine the future development direction of this
project.**

------------------------------------------------------------------------

## Project Architecture

Quant_Data adopts a monorepo architecture consisting of two
complementary components.

### 1. Python Layer --- Quant_Data

The Python application provides high-level data workflows, application
services, and user-facing functionality.

Core responsibilities:

- Market data acquisition through configurable providers.
- Provider abstraction and data-source management.
- Data validation and quality control.
- Data cleaning and transformation.
- Stock universe and trading calendar management.
- Pipeline orchestration and execution management.
- Dataset registration and artifact lineage.
- CSV, Parquet, and Qlib-compatible data export.
- Local dashboard and desktop interface.

### 2. Rust Layer --- quant_engine

The Rust engine is designed to provide performance-critical core
processing and strongly typed infrastructure.

Its development focuses on:

- Strongly typed data structures and contracts.
- High-performance data processing.
- Core validation and transformation logic.
- Reliable error handling.
- Memory-safe resource management.
- Python interoperability through PyO3.

The Rust engine is maintained as an independent Cargo project and is
progressively integrated with the Python application through a dedicated
bridge.

### Architecture Overview

``` text
                 Quant_Data
                          |
             +------------+------------+
             |                         |
        Python Layer               Rust Layer
        Quant_Data                quant_engine
             |                         |
      Application Logic          Core Processing
      Data Providers             Data Contracts
      Pipeline                   Validation
      Management                 Transformation
      Dashboard                  Performance
             |                         |
             +------------+------------+
                          |
                    Python Bridge
                       (PyO3)
                          |
                 Unified Data Workflow
                          |
             +------------+------------+
             |                         |
          Parquet                    Qlib
          CSV                       Export
```

The architecture separates application-level workflows from core
processing components, allowing each layer to be developed, tested, and
maintained independently.

------------------------------------------------------------------------

## Core Capabilities

### 1. Market Data Acquisition

Collect Chinese A-share daily market data through AKShare-backed
providers.

### 2. Provider Abstraction

Separate market data, security universe, trading calendar, and metadata
interfaces from their concrete data-source implementations.

### 3. Data Quality Control

Validate input data, trading-calendar coverage, security identifiers,
adjustment layers, and pipeline artifacts.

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

Register output datasets, track metadata and fingerprints, and support
CSV, Parquet, and Qlib-oriented outputs.

### 9. Artifact Lineage

Maintain artifact metadata, versions, and lineage relationships.

### 10. Local Dashboard

Provide a browser-based interface for monitoring and operating supported
workflows.

### 11. Rust Core Engine

Develop performance-critical processing components with Rust,
emphasizing type safety, memory safety, and predictable execution.

------------------------------------------------------------------------

## Repository Layout

``` text
Quant_Data/
│
├── Quant_Data/                  # Python application
│   ├── providers/
│   ├── source_management/
│   ├── output_management/
│   ├── execution/
│   ├── dashboard/
│   ├── tests/
│   ├── collector.py
│   ├── validator.py
│   ├── cleaner.py
│   ├── pipeline.py
│   ├── qlib_converter.py
│   ├── database.py
│   ├── config.py
│   ├── requirements.txt
│   └── requirements-dev.txt
│
├── quant_engine/                # Rust core engine
│   ├── Cargo.toml
│   ├── Cargo.lock
│   ├── src/
│   └── tests/
│
├── README.md
├── LICENSE
└── .gitignore
```

Local runtime data, databases, virtual environments, and build artifacts
are excluded from version control.

------------------------------------------------------------------------

## Technology Stack

  Technology    Purpose
  ------------- ------------------------------------------
  Python 3.12   Application and data workflows
  Rust          Core processing engine
  PyO3          Python-Rust interoperability
  DuckDB        Local structured data storage
  Parquet       Columnar data storage
  FastAPI       Backend APIs
  AKShare       A-share market data acquisition
  Qlib          Quantitative research data compatibility

------------------------------------------------------------------------

## Installation

### Linux (Ubuntu, Debian, remote VM)

From the repository root:

```bash
# Python 3.12 (with venv), a C compiler, and stable Rust are prerequisites.
./scripts/setup_linux.sh
./scripts/run_linux.sh
```

Use `./scripts/setup_linux.sh --python-only` if you do not need the
Rust acceleration. The dashboard listens on loopback by default; use
SSH port forwarding rather than exposing its unauthenticated API publicly.
See [the Linux guide](INSTALL.linux.md) for system packages, Rust,
testing, and remote-server usage.

### Windows

### 1. Clone the Repository

``` powershell
git clone https://github.com/jzz201413-create/Quant_Data.git

cd Quant_Data
```

### 2. Set Up the Python Environment

``` powershell
cd Quant_Data

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
```

### 3. Build the Rust Engine

Open another PowerShell terminal from the repository root:

``` powershell
cd quant_engine

cargo build --release
cargo test
```

### 4. Python-Rust Integration

The Rust extension is designed to be built and installed through the
project's configured PyO3/maturin workflow.

The exact integration procedure depends on the completed bridge
implementation.

------------------------------------------------------------------------

## Running the Application

Run the Python application from its project directory:

### Run the Data Pipeline

``` powershell
cd Quant_Data

python pipeline.py
```

The pipeline may request a stock universe, date range, adjustment layer,
or operation.

Review the selected universe and date range before starting a collection
or transformation job.

### Run Individual Components

``` powershell
python collector.py
python trading_calendar_collector.py
python validator.py
python cleaner.py
python qlib_converter.py
python universe.py
```

### Start the Local Dashboard

``` powershell
python run_dashboard.py
```

By default, the dashboard is available at:

``` text
http://127.0.0.1:8765/
```

Health endpoint:

``` text
http://127.0.0.1:8765/api/health
```

------------------------------------------------------------------------

## Testing

Linux automated checks:
```bash
(cd quant_engine && cargo test --locked --all-targets)
(cd Quant_Data && .venv/bin/python -m pytest -q)
./scripts/smoke_linux.sh
```

The [Linux integration workflow](.github/workflows/linux-ci.yml) builds the
Rust extension, verifies that it is loaded, and runs the suite and a real
dashboard startup smoke test.

### Python Tests

``` powershell
cd Quant_Data

python -m pytest -q
```

### Rust Tests

``` powershell
cd quant_engine

cargo test

cargo clippy --all-targets -- -D warnings
```

------------------------------------------------------------------------

## Configuration and Storage

The Python application maintains three independent adjustment layers:

  Layer   Meaning                    Typical Location
  ------- -------------------------- -------------------------
  Raw     Unadjusted market prices   `Data/Raw/Stock_Daily/`
  QFQ     Forward-adjusted prices    `Data/QFQ/Stock_Daily/`
  HFQ     Backward-adjusted prices   `Data/HFQ/Stock_Daily/`

The project uses:

- **Parquet** for market-data files.
- **DuckDB** for local structured metadata and ingestion records.
- **Qlib-compatible exports** for quantitative research workflows.

### Historical HS300 Universe Input

The historical HS300 constituent-union mode requires a weekly
constituent snapshot CSV at:

``` text
data/Metadata/hs300_constituents_weekly.csv
```

The CSV must contain a `code` column. `code_name` and `queryDate` are
optional fields used by supported workflows.

Weekly snapshots represent observed membership and should not be
interpreted as exact official constituent-change dates unless the source
data establishes those dates.

------------------------------------------------------------------------

## Design Principles

- **Modularity:** Keep data acquisition, processing, orchestration,
    and delivery independently maintainable.
- **Performance:** Use Rust where performance and strict data
    contracts justify it.
- **Interoperability:** Maintain clear interfaces between Python and
    Rust.
- **Reliability:** Prioritize validation, deterministic behavior, and
    test coverage.
- **Extensibility:** Support additional providers, data formats, and
    quantitative frameworks.
- **Reproducibility:** Track data provenance, metadata, and processing
    artifacts.

------------------------------------------------------------------------

## Development Status

Quant_Data is under active development.

The project is evolving from an established Python-based data
infrastructure application toward a unified Python-Rust architecture.

The existing Python application is retained while Rust-based core
components are progressively developed, tested, and integrated.

------------------------------------------------------------------------

## Versioning and Release

The original Python application has a `v1.0.0` stable baseline.

The unified Python-Rust repository is versioned as `v1.1.0`. This release
establishes the combined project structure, with the Python application
and Rust engine maintained in one repository.

------------------------------------------------------------------------

## Data-Source Attribution

Market data is obtained through AKShare and its upstream data providers.

Availability, field definitions, historical coverage, and update timing
depend on upstream sources and interfaces. Users should independently
verify data suitability for their research.

------------------------------------------------------------------------

## License

This project is released under the MIT License. See [LICENSE](LICENSE).

------------------------------------------------------------------------

**Build the infrastructure behind quantitative research.**

If you find this project useful, consider giving it a ⭐ on GitHub.

[Explore Quant_Data](https://github.com/jzz201413-create/Quant_Data) · [Join Discussions](https://github.com/jzz201413-create/Quant_Data/discussions) · [Report Issues](https://github.com/jzz201413-create/Quant_Data/issues)
