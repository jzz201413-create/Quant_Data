"""
R06 Rust vs NumPy benchmark for Quant_Data.
Run from the Quant_Data project root:
    python benchmark_r06.py

Measures the public Python bridge end-to-end (including NumPy array preparation
and Rust/Python dispatch), with DataFrame construction excluded from timing.
"""
from __future__ import annotations

import statistics
import time

import numpy as np
import pandas as pd
import quant_engine_bridge as bridge


def median_ms(fn, *, warmups: int = 2, repeats: int = 7) -> float:
    for _ in range(warmups):
        fn()
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    return statistics.median(samples)


def make_frame(n: int, seed: int = 20261224) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.001, n)))
    open_ = close * (1.0 + rng.normal(0.0, 0.0005, n))
    high = np.maximum(open_, close) * (1.0 + rng.uniform(0.0, 0.002, n))
    low = np.minimum(open_, close) * (1.0 - rng.uniform(0.0, 0.002, n))
    volume = rng.integers(1_000, 5_000_000, n).astype(np.float64)
    return pd.DataFrame({
        "open": open_, "high": high, "low": low,
        "close": close, "volume": volume,
    })


def run_case(label: str, n: int, rust_available: bool, frame=None, dates=None):
    bridge.RUST_ENGINE_AVAILABLE = rust_available
    if label == "market":
        fn = lambda: bridge.inspect_market_batch(frame, jump_threshold=0.50)
    else:
        fn = lambda: bridge.sort_date_indices(dates)
    return median_ms(fn)


def main() -> None:
    if not bridge.RUST_ENGINE_AVAILABLE:
        raise SystemExit(
            "Rust extension is unavailable in this Quant_Data environment. "
            "Check the installed quant_engine wheel first."
        )

    rust_market = []
    rust_sort = []

    print(f"Bridge: {bridge.__file__}")
    print(f"Rust extension: {bridge.RUST_ENGINE_AVAILABLE}")
    print("\n[Market batch inspection]")

    for n in (1_000, 100_000, 1_000_000):
        frame = make_frame(n)
        numpy_ms = run_case("market", n, False, frame=frame)
        rust_ms = run_case("market", n, True, frame=frame)
        speedup = numpy_ms / rust_ms if rust_ms else float("inf")
        rust_market.append((n, numpy_ms, rust_ms, speedup))
        print(
            f"N={n:>9,} | NumPy={numpy_ms:>9.3f} ms | "
            f"Rust bridge={rust_ms:>9.3f} ms | speedup={speedup:>6.2f}x"
        )

    print("\n[Stable date sorting]")
    rng = np.random.default_rng(20261224)
    for n in (10_000, 100_000, 1_000_000):
        dates = rng.integers(19900101, 20270101, size=n, dtype=np.int64)
        numpy_ms = run_case("sort", n, False, dates=dates)
        rust_ms = run_case("sort", n, True, dates=dates)
        speedup = numpy_ms / rust_ms if rust_ms else float("inf")
        rust_sort.append((n, numpy_ms, rust_ms, speedup))
        print(
            f"N={n:>9,} | NumPy={numpy_ms:>9.3f} ms | "
            f"Rust bridge={rust_ms:>9.3f} ms | speedup={speedup:>6.2f}x"
        )

    # Restore the actual runtime mode.
    bridge.RUST_ENGINE_AVAILABLE = True

    rows = []
    for group, results in (("market", rust_market), ("sort", rust_sort)):
        for n, numpy_ms, rust_ms, speedup in results:
            rows.append({
                "operation": group,
                "rows": n,
                "numpy_median_ms": numpy_ms,
                "rust_bridge_median_ms": rust_ms,
                "speedup": speedup,
            })
    output = pd.DataFrame(rows)
    output.to_csv("benchmark_r06_results.csv", index=False, encoding="utf-8-sig")
    print("\nSaved: benchmark_r06_results.csv")
    print("Note: this measures bridge-level latency; it is not a full pipeline benchmark.")


if __name__ == "__main__":
    main()
