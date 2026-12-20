"""交易日历研究区间边界覆盖契约测试。"""

from datetime import date

import pandas as pd
import pytest

import trading_calendar_collector as calendar


class _QueryResult:
    def __init__(self, dates):
        self._dates = dates

    def fetchdf(self):
        return pd.DataFrame({"trade_date": self._dates})


class _Connection:
    def __init__(self, dates):
        self._dates = dates

    def execute(self, *_args, **_kwargs):
        return _QueryResult(self._dates)


def _ts(*values):
    return {pd.Timestamp(value) for value in values}


def test_non_trading_start_and_end_boundaries_are_accepted():
    # 2026-05-30 为周六；2026-11-30 为周一（假定为交易日）。
    source = _ts(
        "2026-05-29",
        "2026-06-01",
        "2026-11-27",
        "2026-11-30",
        "2026-12-01",
    )
    in_range = [
        date(2026, 6, 1),
        date(2026, 11, 27),
        date(2026, 11, 30),
    ]

    result = calendar.verify_calendar(
        _Connection(in_range),
        pd.Timestamp("2026-05-30"),
        pd.Timestamp("2026-11-30"),
        source,
    )

    assert result["complete"] is True
    assert result["source_covers_start"] is True
    assert result["source_covers_end"] is True
    assert result["missing_count"] == 0
    assert result["extra_count"] == 0


def test_trading_day_boundaries_are_bracketed_by_source_dates():
    source = _ts(
        "2026-05-29",
        "2026-06-01",
        "2026-06-02",
        "2026-06-03",
    )

    result = calendar.verify_calendar(
        _Connection([date(2026, 6, 1), date(2026, 6, 2)]),
        pd.Timestamp("2026-06-01"),
        pd.Timestamp("2026-06-02"),
        source,
    )

    # 起点本身是交易日；起点之前和终点之后均有缓冲交易日。
    assert result["source_covers_start"] is True
    assert result["source_covers_end"] is True


def test_missing_database_trading_date_fails():
    source = _ts(
        "2026-05-29",
        "2026-06-01",
        "2026-06-02",
        "2026-06-03",
    )

    result = calendar.verify_calendar(
        _Connection([date(2026, 6, 1)]),
        pd.Timestamp("2026-06-01"),
        pd.Timestamp("2026-06-02"),
        source,
    )

    assert result["complete"] is False
    assert result["missing_count"] == 1


def test_source_without_pre_start_bracketing_date_fails():
    source = _ts(
        "2026-06-01",
        "2026-06-02",
        "2026-06-03",
    )

    result = calendar.verify_calendar(
        _Connection([date(2026, 6, 1), date(2026, 6, 2)]),
        pd.Timestamp("2026-06-01"),
        pd.Timestamp("2026-06-02"),
        source,
    )

    assert result["source_covers_start"] is False
    assert result["complete"] is False


def test_database_extra_date_fails_exact_set_comparison():
    source = _ts(
        "2026-05-29",
        "2026-06-01",
        "2026-06-02",
        "2026-06-03",
    )

    result = calendar.verify_calendar(
        _Connection([
            date(2026, 6, 1),
            date(2026, 6, 2),
            date(2026, 6, 4),
        ]),
        pd.Timestamp("2026-06-01"),
        pd.Timestamp("2026-06-02"),
        source,
    )

    assert result["extra_count"] == 1
    assert result["complete"] is False


def test_empty_external_calendar_raises():
    with pytest.raises(ValueError, match="外部交易日历为空"):
        calendar.verify_calendar(
            _Connection([]),
            pd.Timestamp("2026-06-01"),
            pd.Timestamp("2026-06-02"),
            set(),
        )
