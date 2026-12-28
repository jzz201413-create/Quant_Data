# Linux portability and I/O validation (2026-12-28)

## Environment

- Linux x86_64 cloud VM, 9 visible CPU threads, approximately 9.7 GiB RAM.
- CPython 3.12.16, Rust 1.101.0, maturin 1.17.1, NumPy 2.2.6, pandas 2.3.3, PyArrow 23.0.1, psutil 7.2.2.
- Source baseline: `0bdbf52` (main before Linux work).
- No real trading data, API keys, user database, or external provider was modified.

## Functional validation

- Installed dependencies and compiled the release-mode Rust extension; Python bridge confirmed active.
- Rust: 25 passing tests.
- Python: 385 passing tests, including Rust/NumPy parity, Linux launcher and single-read regression tests. Test import mode was corrected so archived module copies under tests/ cannot shadow production code.
- Python-only baseline: 368 passing tests, 9 Rust-related skips (prior to Linux changes).
- Real dashboard startup and HTTP health endpoint succeeded from an isolated runtime directory.
- Synthetic 10-symbol x 1,200-row x 3-layer fixture: baseline and optimized code yielded equal audited counts, cleaned Parquet data and quarantine Parquet data with each backend (NumPy and Rust) separately.

## Performance observations

The cleaner previously decoded each source Parquet file twice (row count and cleaning). It now reads once and reuses that frame. The regression test asserts exactly one input read.

Same synthetic 20-symbol x 2,000-row x 3-layer benchmark (120,000 rows), before/after on the same cloud VM:

| Backend | Before cleaner (s) | After cleaner (s) | Before validator + cleaner (s) | After total (s) |
|---|---:|---:|---:|---:|
| NumPy | 1.628 | 1.315 | 4.025 | 3.613 |
| Rust bridge | 1.513 | 1.319 | 4.030 | 3.844 |

Cleaner elapsed time fell by roughly 19% (NumPy) and 13% (Rust) in these individual runs. They are exploratory single-run timings, not statistical speedup estimates or a comparison with another machine. The deterministic reduction in input reads does not depend on machine speed. The two backend outputs were equivalent in both benchmark runs.

On 1,000,000-row bridge-level tests, the Rust market inspection was 1.59x and stable date sorting was 1.91x faster than NumPy. For the 100,000-row market test, Rust was slower (0.86x). Full validator + cleaner throughput remains I/O and pandas dominated here; Rust is not uniformly faster.

Raw reports: [before](r06_20261228_165640/benchmark_summary.csv), [after](r06_20261228_165821/benchmark_summary.csv), [bridge-level timings](r06_20261228_165821/bridge_benchmark.csv). The earlier `profile_supported` flag only described the presence of an explicit parameter; the actual cleaner generates profile CSVs automatically. This ambiguity is fixed in the current benchmark script.

No Windows or Linux GUI browser launch has been exercised on another physical machine. Live AKShare provider collection and full-market workloads remain separate acceptance tests.
