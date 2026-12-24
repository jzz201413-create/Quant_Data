"""
Quant_Data R06 end-to-end benchmark.

Run from the Quant_Data project root:
    python benchmark_r06_e2e.py

The script creates synthetic Raw/QFQ/HFQ Parquet fixtures in a temporary
directory. It does not read or modify the project's real market data.
It runs the actual validator.run_audit and cleaner.run_cleaner functions twice:
once with the NumPy fallback and once with the Rust extension.

Optional size controls:
    $env:QD_BENCH_SYMBOLS = "30"
    $env:QD_BENCH_ROWS = "2500"
    python benchmark_r06_e2e.py
"""
from __future__ import annotations
import inspect

import hashlib
import importlib
import os
import shutil
import statistics
import tempfile
import threading
import time
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

import quant_engine_bridge as bridge
import validator
import cleaner


LAYERS = ("Raw", "QFQ", "HFQ")


class PeakRSS:
    """Best-effort process RSS sampler; reports None if psutil is unavailable."""

    def __init__(self, interval: float = 0.01):
        self.interval = interval
        self.peak = None
        self._stop = threading.Event()
        self._thread = None
        try:
            import psutil
            self._process = psutil.Process()
        except Exception:
            self._process = None

    def _sample(self):
        while not self._stop.is_set():
            try:
                value = self._process.memory_info().rss
                self.peak = value if self.peak is None else max(
                    self.peak, value)
            except Exception:
                pass
            self._stop.wait(self.interval)

    def __enter__(self):
        if self._process is not None:
            self._thread = threading.Thread(target=self._sample, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        if self._thread is not None:
            self._thread.join()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_fixture(root: Path, symbols: int, rows: int) -> dict[str, Path]:
    rng = np.random.default_rng(20261224)
    dates = pd.bdate_range("2010-01-04", periods=rows)
    sources = {}

    for layer in LAYERS:
        directory = root / "source" / layer
        directory.mkdir(parents=True, exist_ok=True)
        sources[layer] = directory

        for i in range(symbols):
            symbol = f"{i + 1:06d}"
            close = 20.0 * np.exp(np.cumsum(rng.normal(0.0, 0.0015, rows)))
            open_ = close * (1.0 + rng.normal(0.0, 0.0008, rows))
            high = np.maximum(open_, close) * \
                (1.0 + rng.uniform(0.0, 0.002, rows))
            low = np.minimum(open_, close) * \
                (1.0 - rng.uniform(0.0, 0.002, rows))
            volume = rng.integers(10_000, 5_000_000, rows).astype(float)
            amount = volume * close

            # Apply a constant per-row adjustment factor to all OHLC prices.
            # This keeps OHLC ratios internally consistent for the adjustment audit.
            factor = 1.0 if layer == "Raw" else (
                0.90 if layer == "QFQ" else 1.10)
            open_ *= factor
            high *= factor
            low *= factor
            close *= factor

            df = pd.DataFrame({
                "trade_date": dates,
                "symbol": symbol,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "amount": amount,
            })

            # Deterministic data-quality cases shared across execution modes.
            if rows >= 20:
                df.loc[5, "volume"] = np.nan
                df.loc[7, "close"] = 0.0
                df.loc[9, "high"] = df.loc[9, "low"] * 0.5
                df.loc[11, "close"] = df.loc[10, "close"] * 2.0
                if layer != "QFQ":
                    df.loc[13, "open"] = -abs(df.loc[13, "open"])
                else:
                    # A fully negative QFQ OHLC bar is retained by policy.
                    df.loc[15, ["open", "high", "low", "close"]] = [
                        -1.02, -0.98, -1.05, -1.00
                    ]

            # One duplicated full record; Cleaner should remove the duplicate.
            if rows >= 30:
                df = pd.concat([df, df.iloc[[20]]], ignore_index=True)

            df.to_parquet(directory / f"{symbol}.parquet", index=False)

    return sources


def timed_call(fn):
    with PeakRSS() as memory:
        start = time.perf_counter()
        result = fn()
        elapsed = time.perf_counter() - start
    return result, elapsed, memory.peak


def normalize_frame(df: pd.DataFrame, ignore_columns=()):
    out = df.drop(columns=list(ignore_columns), errors="ignore").copy()
    if out.empty:
        return out.reset_index(drop=True)
    sort_cols = [c for c in (
        "dataset", "symbol", "category", "severity", "trade_date") if c in out]
    if sort_cols:
        out = out.sort_values(sort_cols, kind="mergesort", na_position="first")
    return out.reset_index(drop=True)


def compare_frames(left, right, label, ignore_columns=()):
    a = normalize_frame(left, ignore_columns)
    b = normalize_frame(right, ignore_columns)
    try:
        pd.testing.assert_frame_equal(
            a, b, check_dtype=False, check_like=False)
    except AssertionError as exc:
        raise AssertionError(
            f"{label} differs between NumPy and Rust runs:\n{exc}") from exc


def run_one_mode(mode: str, use_rust: bool, sources: dict[str, Path], work: Path):
    """Run one backend while collecting optional Cleaner stage profiling."""
    bridge.RUST_ENGINE_AVAILABLE = use_rust

    report_dir = work / mode / "reports"
    clean_dir = work / mode / "cleaned"
    quarantine_dir = work / mode / "quarantine"
    report_dir.mkdir(parents=True, exist_ok=True)

    validator_result, validator_seconds, validator_peak = timed_call(
        lambda: validator.run_audit(
            data_dirs=sources,
            database_path=work / "nonexistent_test_only.duckdb",
            price_jump_threshold=0.50,
        )
    )
    summary, coverage, issues = validator_result
    validator.write_reports(summary, coverage, issues, report_dir=report_dir)

    # The benchmark replaces metadata loading only inside this isolated run.
    original_load_metadata = cleaner.load_metadata
    cleaner.load_metadata = lambda: {}
    cleaner_signature = inspect.signature(cleaner.run_cleaner)
    profile_supported = "profile" in cleaner_signature.parameters
    cleaner_kwargs = dict(
        layers=list(LAYERS),
        price_jump_threshold=0.50,
        data_dirs=sources,
        clean_root=clean_dir,
        quarantine_root=quarantine_dir,
        report_dir=report_dir,
        validator_report=report_dir / "validator_issues.csv",
    )
    if profile_supported:
        cleaner_kwargs["profile"] = True

    try:
        cleaner_result, cleaner_seconds, cleaner_peak = timed_call(
            lambda: cleaner.run_cleaner(**cleaner_kwargs)
        )
    finally:
        cleaner.load_metadata = original_load_metadata

    cleaner_summary, cleaner_issues = cleaner_result
    profile_candidates = sorted(report_dir.glob("*cleaner*profile*.csv"))
    profile_candidates += [
        p for p in sorted(report_dir.glob("*profile*.csv"))
        if p not in profile_candidates
    ]

    return {
        "mode": mode,
        "validator_summary": summary,
        "validator_coverage": coverage,
        "validator_issues": issues,
        "cleaner_summary": cleaner_summary,
        "cleaner_issues": cleaner_issues,
        "validator_seconds": validator_seconds,
        "cleaner_seconds": cleaner_seconds,
        "validator_peak_rss": validator_peak,
        "cleaner_peak_rss": cleaner_peak,
        "clean_dir": clean_dir,
        "quarantine_dir": quarantine_dir,
        "report_dir": report_dir,
        "profile_supported": profile_supported,
        "profile_files": profile_candidates,
    }


def compare_output_trees(left_root: Path, right_root: Path, label: str):
    left_files = sorted(p.relative_to(left_root)
                        for p in left_root.rglob("*.parquet"))
    right_files = sorted(p.relative_to(right_root)
                         for p in right_root.rglob("*.parquet"))
    if left_files != right_files:
        raise AssertionError(
            f"{label} file list differs: NumPy={len(left_files)}, Rust={len(right_files)}"
        )
    for rel in left_files:
        a = pd.read_parquet(left_root / rel)
        b = pd.read_parquet(right_root / rel)
        compare_frames(a, b, f"{label}/{rel}")


def fmt_mb(value):
    return "N/A (psutil not installed)" if value is None else f"{value / 1024**2:.1f} MB"


def main():
    if not bridge.RUST_ENGINE_AVAILABLE:
        raise SystemExit(
            "Rust extension is unavailable. Activate Quant_Data .venv and verify "
            "import quant_engine_bridge; print(b.RUST_ENGINE_AVAILABLE)."
        )

    symbols = int(os.getenv("QD_BENCH_SYMBOLS", "20"))
    rows = int(os.getenv("QD_BENCH_ROWS", "2000"))
    if symbols < 1 or rows < 30:
        raise SystemExit("QD_BENCH_SYMBOLS must be >= 1 and QD_BENCH_ROWS must be >= 30.")

    project_dir = Path(__file__).resolve().parent
    output_dir = project_dir / "benchmark_reports" / ("r06_" + time.strftime("%Y%m%d_%H%M%S"))
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Validator module: {Path(validator.__file__).resolve()}")
    print(f"Cleaner module:   {Path(cleaner.__file__).resolve()}")
    print(f"Bridge module:    {Path(bridge.__file__).resolve()}")
    profile_supported = "profile" in inspect.signature(cleaner.run_cleaner).parameters
    print(f"Cleaner profiling parameter: {'SUPPORTED' if profile_supported else 'NOT SUPPORTED'}")
    print(f"Rust available:   {bridge.RUST_ENGINE_AVAILABLE}")
    print(f"Fixture size:     {symbols} symbols x {rows} rows x 3 layers")
    print(f"Persistent reports: {output_dir}")
    print("Real project data and production database will NOT be touched.")

    profile_frames = []
    run_rows = []
    with tempfile.TemporaryDirectory(prefix="quant_data_r06_e2e_") as temp:
        root = Path(temp)
        sources = make_fixture(root, symbols, rows)
        work = root / "runs"
        numpy_result = run_one_mode("numpy", False, sources, work)
        rust_result = run_one_mode("rust", True, sources, work)

        print("\n[Correctness comparison]")
        compare_frames(numpy_result["validator_summary"], rust_result["validator_summary"], "Validator summary")
        compare_frames(numpy_result["validator_coverage"], rust_result["validator_coverage"], "Validator coverage")
        compare_frames(numpy_result["validator_issues"], rust_result["validator_issues"], "Validator issues")
        compare_frames(numpy_result["cleaner_summary"], rust_result["cleaner_summary"],
                       "Cleaner summary", ignore_columns=("elapsed_seconds",))
        compare_frames(numpy_result["cleaner_issues"], rust_result["cleaner_issues"], "Cleaner issues")
        compare_output_trees(numpy_result["clean_dir"], rust_result["clean_dir"], "Cleaned")
        compare_output_trees(numpy_result["quarantine_dir"], rust_result["quarantine_dir"], "Quarantine")
        print("PASS: reports, cleaned Parquet and quarantine Parquet are equivalent.")

        print("\n[End-to-end timings]")
        for stage in ("validator", "cleaner"):
            n, r = numpy_result[f"{stage}_seconds"], rust_result[f"{stage}_seconds"]
            print(f"{stage:10s} | NumPy={n:8.3f}s | Rust={r:8.3f}s | speedup={n / r if r else float('inf'):.2f}x")
            print(f"{'':10s} | NumPy peak RSS={fmt_mb(numpy_result[f'{stage}_peak_rss'])} | Rust peak RSS={fmt_mb(rust_result[f'{stage}_peak_rss'])}")

        for result in (numpy_result, rust_result):
            run_rows.append({
                "mode": result["mode"],
                "validator_seconds": result["validator_seconds"],
                "cleaner_seconds": result["cleaner_seconds"],
                "validator_peak_rss_bytes": result["validator_peak_rss"],
                "cleaner_peak_rss_bytes": result["cleaner_peak_rss"],
                "profile_supported": result["profile_supported"],
                "profile_csv_found": bool(result["profile_files"]),
            })
            for profile_path in result["profile_files"]:
                try:
                    frame = pd.read_csv(profile_path)
                    frame.insert(0, "mode", result["mode"])
                    profile_frames.append(frame)
                    destination = output_dir / f"{result['mode']}_{profile_path.name}"
                    shutil.copy2(profile_path, destination)
                    print(f"Saved Cleaner profile: {destination}")
                except Exception as exc:
                    print(f"WARNING: could not read profile {profile_path}: {exc}")

        n_total = numpy_result["validator_seconds"] + numpy_result["cleaner_seconds"]
        r_total = rust_result["validator_seconds"] + rust_result["cleaner_seconds"]
        print(f"{'TOTAL':10s} | NumPy={n_total:8.3f}s | Rust={r_total:8.3f}s | speedup={n_total / r_total if r_total else float('inf'):.2f}x")

        pd.DataFrame(run_rows).to_csv(output_dir / "benchmark_summary.csv", index=False, encoding="utf-8-sig")
        if profile_frames:
            pd.concat(profile_frames, ignore_index=True, sort=False).to_csv(
                output_dir / "cleaner_profile_combined.csv", index=False, encoding="utf-8-sig"
            )

        print("\n[Cleaner profiling status]")
        for result in (numpy_result, rust_result):
            print(f"{result['mode']}: profile parameter={result['profile_supported']}, CSV files={len(result['profile_files'])}")
        if not all(result["profile_supported"] for result in (numpy_result, rust_result)):
            print("WARNING: installed cleaner.run_cleaner() has no 'profile' parameter; internal stage timing cannot be collected by this benchmark.")
        elif not any(result["profile_files"] for result in (numpy_result, rust_result)):
            print("WARNING: profiling requested but no profile CSV was produced; inspect cleaner.py profiling implementation.")
        print(f"\nBenchmark reports saved permanently to: {output_dir}")
        print("Benchmark complete. Temporary fixtures will now be deleted.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        raise
