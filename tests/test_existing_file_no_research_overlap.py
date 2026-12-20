from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

import collector
import pipeline


@pytest.fixture
def collection_strategy():
    return SimpleNamespace(backfill_history=True, update_recent=True)


def _write_dates(path, dates):
    pd.DataFrame({
        "trade_date": pd.to_datetime(dates),
        "symbol": ["000001"] * len(dates),
        "adjust": [""] * len(dates),
    }).to_parquet(path, index=False)


def test_collector_backfills_full_range_when_existing_file_is_entirely_future(
    tmp_path, collection_strategy
):
    path = tmp_path / "000001.parquet"
    _write_dates(path, ["2026-11-17", "2026-11-27"])

    ranges, status = collector.get_fetch_ranges(
        "000001",
        path,
        {"000001": {"list_date": date(1991, 4, 3), "delist_date": None}},
        collection_strategy,
        (date(2016, 11, 6), date(2025, 12, 4)),
    )

    assert status == "NO_RESEARCH_OVERLAP"
    assert ranges == [(date(2016, 11, 6), date(2025, 12, 4))]


def test_collector_fetches_full_range_when_existing_file_ends_before_research(
    tmp_path, collection_strategy
):
    path = tmp_path / "000001.parquet"
    _write_dates(path, ["2010-01-04", "2015-12-31"])

    ranges, status = collector.get_fetch_ranges(
        "000001",
        path,
        {"000001": {"list_date": date(1991, 4, 3), "delist_date": None}},
        collection_strategy,
        (date(2016, 11, 6), date(2025, 12, 4)),
    )

    assert status == "NO_RESEARCH_OVERLAP"
    assert ranges == [(date(2016, 11, 6), date(2025, 12, 4))]


def test_pipeline_creates_repair_task_for_existing_file_without_in_scope_data(
    tmp_path, monkeypatch
):
    _write_dates(
        tmp_path / "000001.parquet",
        ["2026-11-17", "2026-11-27"],
    )

    monkeypatch.setattr(pipeline, "_raw_dir", lambda adjust: tmp_path)
    monkeypatch.setattr(
        pipeline.validator,
        "load_stock_metadata",
        lambda: pd.DataFrame([{
            "symbol": "000001",
            "list_date": pd.Timestamp("1991-04-03"),
            "delist_date": pd.NaT,
        }]),
    )
    monkeypatch.setattr(
        pipeline.validator,
        "load_trading_calendar",
        lambda start, end, fallback_dates=None: (
            [pd.Timestamp("2016-11-07"), pd.Timestamp("2016-11-08")],
            "trading_calendar",
        ),
    )

    request = pipeline.PipelineRequest(
        stocks=[{"symbol": "000001", "name": "平安银行"}],
        start_date=date(2016, 11, 6),
        end_date=date(2025, 12, 4),
        adjust="",
    )

    result = pipeline.inspect_parquet(request)

    assert result["status"] == "COLLECTION_REQUIRED"
    assert result["incomplete"] == ["000001"]
    assert len(result["repair_tasks"]) == 1
    assert result["repair_tasks"][0]["reason"] == "no_research_overlap"
    assert result["repair_tasks"][0]["intervals"] == [{
        "start_date": "2016-11-06",
        "end_date": "2025-12-04",
    }]


def test_pipeline_does_not_auto_collect_partial_gaps_that_may_be_suspensions(
    tmp_path, monkeypatch
):
    _write_dates(tmp_path / "000001.parquet", ["2016-11-07"])

    monkeypatch.setattr(pipeline, "_raw_dir", lambda adjust: tmp_path)
    monkeypatch.setattr(
        pipeline.validator,
        "load_stock_metadata",
        lambda: pd.DataFrame([{
            "symbol": "000001",
            "list_date": pd.Timestamp("1991-04-03"),
            "delist_date": pd.NaT,
        }]),
    )
    monkeypatch.setattr(
        pipeline.validator,
        "load_trading_calendar",
        lambda start, end, fallback_dates=None: (
            [
                pd.Timestamp("2016-11-07"),
                pd.Timestamp("2016-11-08"),
                pd.Timestamp("2016-11-09"),
            ],
            "trading_calendar",
        ),
    )

    request = pipeline.PipelineRequest(
        stocks=[{"symbol": "000001", "name": "平安银行"}],
        start_date=date(2016, 11, 7),
        end_date=date(2016, 11, 9),
        adjust="",
    )

    result = pipeline.inspect_parquet(request)

    assert result["status"] == "WARNING"
    assert result["repair_tasks"] == []
    assert result["incomplete"] == ["000001"]
    assert result["warnings"][0]["category"] == "suspension_or_market_data_gap"
