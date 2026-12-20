from concurrent.futures import ThreadPoolExecutor
from datetime import date
import threading
import time

import pandas as pd

import collector


def test_save_data_uses_storage_owned_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(collector.config, "PROJECT_ROOT", tmp_path)
    entered = []
    guard = threading.Lock()
    active = 0
    maximum_active = 0

    def fake_save(df, file_path, symbol, adjust):
        nonlocal active, maximum_active
        with guard:
            entered.append(symbol)
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.08)
        with guard:
            active -= 1
        return 1

    monkeypatch.setattr(collector, "_save_data_unlocked", fake_save)
    frame = pd.DataFrame()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda _: collector.save_data(frame, tmp_path / "600519.parquet",
                                          "600519", "raw"),
            range(2),
        ))

    assert results == [1, 1]
    assert entered == ["600519", "600519"]
    assert maximum_active == 1


def test_market_daily_lock_uses_canonical_adjustment_and_symbol(tmp_path, monkeypatch):
    monkeypatch.setattr(collector.config, "PROJECT_ROOT", tmp_path)
    assert collector._market_daily_resource("600519", "") == (
        "market-daily:raw:600519"
    )
    assert collector._market_daily_resource("600519", "qfq") == (
        "market-daily:qfq:600519"
    )


def test_log_failure_does_not_relabel_committed_parquet_as_failed(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(collector.config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(
        collector.config,
        "get_adjustment_paths",
        lambda adjust: (tmp_path / "data", tmp_path / "log.csv", "daily_raw"),
    )
    monkeypatch.setattr(
        collector,
        "get_fetch_ranges",
        lambda *args, **kwargs: ([(date(2026, 1, 2), date(2026, 1, 2))], "NEW_FILE"),
    )
    frame = pd.DataFrame({
        "trade_date": [pd.Timestamp("2026-01-02")],
        "symbol": ["600519"],
        "open": [10.0],
        "close": [10.0],
        "high": [11.0],
        "low": [9.0],
        "volume": [100],
        "amount": [1000.0],
        "amplitude": [1.0],
        "change_pct": [0.0],
        "change_amount": [0.0],
        "turnover": [0.1],
        "adjust": ["raw"],
    })
    monkeypatch.setattr(collector, "fetch_with_retry", lambda *a: frame.copy())
    monkeypatch.setattr(collector, "_save_data_unlocked", lambda *a: 1)

    def fail_csv(*args, **kwargs):
        raise OSError("disk full")

    def fail_duckdb(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(collector, "write_csv_log", fail_csv)
    monkeypatch.setattr(collector, "write_ingestion_log", fail_duckdb)

    result = collector.collect_one_stock(
        {"symbol": "600519", "name": "贵州茅台"},
        {},
        object(),
        "raw",
        (date(2026, 1, 1), date(2026, 1, 3)),
    )

    assert result["status"] == "SUCCESS"
    assert result["data_committed"] is True
    assert result["log_status"] == "DEGRADED"
    assert len(result["log_errors"]) == 2


def test_csv_log_append_has_a_shared_file_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(collector.config, "PROJECT_ROOT", tmp_path)
    active = 0
    maximum_active = 0
    guard = threading.Lock()

    def fake_append(*args, **kwargs):
        nonlocal active, maximum_active
        with guard:
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.05)
        with guard:
            active -= 1

    monkeypatch.setattr(collector, "_write_csv_log_unlocked", fake_append)
    log_file = tmp_path / "logs" / "ingestion.csv"

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(
            lambda i: collector.write_csv_log(
                f"{i:06d}", "name", "SUCCESS", 1, log_file
            ),
            range(2),
        ))

    assert maximum_active == 1
