from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

import config
import database
import pipeline_registry
import qlib_converter
import universe


def test_adjustment_paths_are_distinct_and_consistent():
    raw = config.get_adjustment_paths("")
    qfq = config.get_adjustment_paths("qfq")
    hfq = config.get_adjustment_paths("hfq")

    assert raw[0] == config.RAW_DATA_DIR
    assert qfq[0] == config.QFQ_DATA_DIR
    assert hfq[0] == config.HFQ_DATA_DIR
    assert len({raw[0], qfq[0], hfq[0]}) == 3
    assert len({raw[1], qfq[1], hfq[1]}) == 3


def test_unknown_adjustment_is_rejected():
    with pytest.raises(ValueError):
        config.get_adjustment_paths("invalid")


def test_ensure_project_directories_creates_configured_paths(tmp_path, monkeypatch):
    names = [
        "RAW_DATA_DIR",
        "QFQ_DATA_DIR",
        "HFQ_DATA_DIR",
        "METADATA_DIR",
        "REPORT_DIR",
        "DATABASE_DIR",
        "QLIB_DATA_DIR",
        "UNIVERSE_DATA_DIR",
        "MARKET_CAP_BUCKETS_DIR",
    ]

    for name in names:
        monkeypatch.setattr(config, name, tmp_path / name)

    config.ensure_project_directories()

    for name in names:
        assert (tmp_path / name).is_dir()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("600000", "600000"),
        ("sh.600000", "600000"),
        ("SZ.000001", "000001"),
        ("600000.0", "600000"),
        (" 300750 ", "300750"),
        ("invalid", None),
        ("12345", None),
        (None, None),
    ],
)
def test_normalize_symbol(value, expected):
    assert universe.normalize_symbol(value) == expected


def test_universe_deduplication_keeps_first_valid_record_and_metadata():
    records = [
        {"symbol": "600000", "name": "", "universe_mode": "historical_hs300"},
        {"symbol": "sh.600000", "name": "浦发银行"},
        {"symbol": "bad", "name": "invalid"},
        {"symbol": "000001", "name": "平安银行"},
    ]

    result = universe.deduplicate_stocks(records)

    assert [item["symbol"] for item in result] == ["000001", "600000"]
    sh = next(item for item in result if item["symbol"] == "600000")
    assert sh["name"] == "浦发银行"
    assert sh["universe_mode"] == "historical_hs300"


def test_qlib_instrument_mapping():
    assert qlib_converter.to_qlib_instrument("600000") == "sh600000"
    assert qlib_converter.to_qlib_instrument("000001") == "sz000001"
    assert qlib_converter.to_qlib_instrument("830001") == "bj830001"

    with pytest.raises(qlib_converter.ConversionError):
        qlib_converter.to_qlib_instrument("not-a-code")


def test_qlib_converter_validates_minimal_parquet(tmp_path):
    source = tmp_path / "600000.parquet"
    frame = pd.DataFrame(
        {
            "trade_date": ["2024-01-02", "2024-01-03"],
            "symbol": ["600000", "600000"],
            "open": [10.0, 10.2],
            "high": [10.5, 10.6],
            "low": [9.8, 10.0],
            "close": [10.2, 10.4],
            "volume": [1000.0, 1200.0],
        }
    )
    frame.to_parquet(source, index=False)

    result = qlib_converter._read_and_validate(source, "bfq")

    assert len(result) == 2
    assert result["instrument"].tolist() == ["sh600000", "sh600000"]
    assert result["trade_date"].is_monotonic_increasing


def test_qlib_converter_rejects_symbol_filename_mismatch(tmp_path):
    source = tmp_path / "600000.parquet"
    pd.DataFrame(
        {
            "trade_date": ["2024-01-02"],
            "symbol": ["000001"],
            "open": [10.0],
            "high": [10.5],
            "low": [9.8],
            "close": [10.2],
            "volume": [1000.0],
        }
    ).to_parquet(source, index=False)

    with pytest.raises(qlib_converter.ConversionError, match="does not match filename"):
        qlib_converter._read_and_validate(source, "bfq")


def test_database_initialization_creates_expected_tables(tmp_path, monkeypatch):
    # Redirect every configured directory so the test never touches the
    # developer's real Quant_Data data or database folders.
    directory_names = [
        "RAW_DATA_DIR",
        "QFQ_DATA_DIR",
        "HFQ_DATA_DIR",
        "METADATA_DIR",
        "REPORT_DIR",
        "DATABASE_DIR",
        "QLIB_DATA_DIR",
        "UNIVERSE_DATA_DIR",
        "MARKET_CAP_BUCKETS_DIR",
    ]
    for name in directory_names:
        monkeypatch.setattr(config, name, tmp_path / name)

    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "test.duckdb")

    database.initialize_database()

    con = database.duckdb.connect(str(config.DATABASE_PATH), read_only=True)
    try:
        names = {
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='main'"
            ).fetchall()
        }
    finally:
        con.close()

    assert {
        "stock_basic",
        "stock_daily",
        "index_daily",
        "index_constituents",
        "ingestion_log",
    }.issubset(names)


def test_pipeline_manifest_round_trip_and_corrupt_json(tmp_path):
    manifest = {
        "pool_fingerprint": "abc",
        "start_date": "2020-01-01",
        "end_date": "2024-01-01",
    }

    pipeline_registry.write_manifest(tmp_path, manifest)
    assert pipeline_registry.load_manifest(tmp_path) == manifest

    pipeline_registry.manifest_path(
        tmp_path).write_text("{broken", encoding="utf-8")
    assert pipeline_registry.load_manifest(tmp_path) is None
