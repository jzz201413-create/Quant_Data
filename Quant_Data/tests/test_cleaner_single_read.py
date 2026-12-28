"""The cleaner should count and clean rows from one Parquet decode."""
from pathlib import Path

import pandas as pd

import cleaner


def test_run_cleaner_reads_each_source_parquet_once(tmp_path, monkeypatch):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    source = input_dir / "000001.parquet"
    pd.DataFrame({
        "trade_date": pd.to_datetime(["2026-01-05", "2026-01-06"]),
        "symbol": ["000001", "000001"],
        "open": [10.0, 10.1],
        "high": [10.2, 10.3],
        "low": [9.9, 10.0],
        "close": [10.1, 10.2],
        "volume": [1000, 1200],
        "amount": [10100, 12240],
    }).to_parquet(source, index=False)

    original_read = pd.read_parquet
    reads = []

    def counted_read(file, *args, **kwargs):
        if isinstance(file, (str, Path)) and Path(file) == source:
            reads.append(file)
        return original_read(file, *args, **kwargs)

    monkeypatch.setattr(cleaner.pd, "read_parquet", counted_read)
    monkeypatch.setattr(cleaner, "load_metadata", lambda: {})
    reports = tmp_path / "reports"
    summary, _ = cleaner.run_cleaner(
        layers=["Raw"], data_dirs={"Raw": input_dir},
        clean_root=tmp_path / "clean", quarantine_root=tmp_path / "quarantine",
        report_dir=reports, validator_report=reports / "no_validator.csv",
    )

    assert len(reads) == 1
    assert summary.iloc[0]["source_rows"] == 2
    assert summary.iloc[0]["cleaned_rows"] == 2
    profile = pd.read_csv(reports / "cleaner_profile.csv")
    assert "parquet_read_shared" in profile["stage"].values
    assert "parquet_read_inside_clean_file" not in profile["stage"].values
