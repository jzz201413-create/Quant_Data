from datetime import date

import pandas as pd
import pytest

import collector
from providers.models import CANONICAL_MARKET_DAILY_COLUMNS


# ============================================================
# Mock Provider
# ============================================================

class MockMarketProvider:

    def __init__(self, frame=None, error=None):
        self.frame = frame
        self.error = error
        self.calls = []

    def fetch_daily(
        self,
        symbol,
        start_date,
        end_date,
        adjustment="raw",
    ):
        self.calls.append({
            "symbol": symbol,
            "start_date": start_date,
            "end_date": end_date,
            "adjustment": adjustment,
        })

        if self.error:
            raise self.error

        return self.frame.copy()


# ============================================================
# 测试数据
# ============================================================

def make_market_frame():

    return pd.DataFrame({
        "trade_date": ["2026-12-01", "2026-12-02"],
        "symbol": ["600519", "600519"],
        "open": [1438.73, 1444.98],
        "high": [1460.00, 1465.00],
        "low": [1430.00, 1438.00],
        "close": [1455.46, 1456.18],
        "volume": [10000, 12000],
        "amount": [1000000, 1200000],
        "adjust": ["raw", "raw"],
        "amplitude": [1.5, 1.2],
        "change_pct": [0.5, 0.1],
        "change_amount": [7.0, 1.0],
        "turnover": [0.0031, 0.0032],
    })


@pytest.fixture
def mock_provider(monkeypatch):

    provider = MockMarketProvider(
        frame=make_market_frame()
    )

    monkeypatch.setattr(
        collector,
        "_market_provider",
        provider
    )

    monkeypatch.setattr(
        collector.config,
        "get_adjustment_paths",
        lambda adjust: (None, None, None)
    )

    return provider


# ============================================================
# 1. 正常获取行情
# ============================================================

@pytest.mark.parametrize(
    "adjust, expected",
    [
        ("", "raw"),
        ("qfq", "qfq"),
        ("hfq", "hfq"),
    ]
)
def test_fetch_stock_daily_adjustment_mapping(
    mock_provider,
    adjust,
    expected,
):

    mock_provider.frame["adjust"] = expected

    df = collector.fetch_stock_daily(
        "600519",
        "20261201",
        "20261202",
        adjust,
    )

    assert not df.empty

    assert mock_provider.calls[0]["adjustment"] == expected

    assert mock_provider.calls[0]["start_date"] == date(2026, 12, 1)

    assert mock_provider.calls[0]["end_date"] == date(2026, 12, 2)

    assert df["symbol"].tolist() == ["600519", "600519"]

    expected_adjust = "raw" if adjust == "" else adjust
    assert df["adjust"].tolist() == [expected_adjust, expected_adjust]

    assert list(df.columns) == collector.OUTPUT_COLUMNS


# ============================================================
# 2. Provider 返回空数据
# ============================================================

def test_fetch_stock_daily_empty(monkeypatch):

    provider = MockMarketProvider(
        frame=pd.DataFrame(columns=CANONICAL_MARKET_DAILY_COLUMNS)
    )

    monkeypatch.setattr(
        collector,
        "_market_provider",
        provider
    )

    monkeypatch.setattr(
        collector.config,
        "get_adjustment_paths",
        lambda adjust: (None, None, None)
    )

    df = collector.fetch_stock_daily(
        "600519",
        "20261201",
        "20261202",
        "qfq",
    )

    assert df.empty

    assert list(df.columns) == collector.OUTPUT_COLUMNS


def test_fetch_stock_daily_materializes_missing_optional_metrics(monkeypatch):
    frame = make_market_frame().drop(columns=["amplitude", "change_pct", "change_amount", "turnover"])
    frame["adjust"] = "qfq"
    provider = MockMarketProvider(frame=frame)
    monkeypatch.setattr(collector, "_market_provider", provider)
    monkeypatch.setattr(collector.config, "get_adjustment_paths", lambda adjust: (None, None, None))

    result = collector.fetch_stock_daily("600519", "20261201", "20261202", "qfq")

    assert list(result.columns) == collector.OUTPUT_COLUMNS
    assert result["amplitude"].isna().all()
    assert result["change_pct"].isna().all()
    assert result["change_amount"].isna().all()
    assert result["turnover"].isna().all()


# ============================================================
# 3. Provider 返回缺失字段
# ============================================================

def test_fetch_stock_daily_missing_columns(monkeypatch):

    frame = make_market_frame().drop(
        columns=["close"]
    )

    provider = MockMarketProvider(frame=frame)

    monkeypatch.setattr(
        collector,
        "_market_provider",
        provider
    )

    monkeypatch.setattr(
        collector.config,
        "get_adjustment_paths",
        lambda adjust: (None, None, None)
    )

    with pytest.raises(ValueError, match="close"):

        collector.fetch_stock_daily(
            "600519",
            "20261201",
            "20261202",
            "qfq",
        )


# ============================================================
# 4. Provider 请求失败时重试
# ============================================================

def test_fetch_with_retry(monkeypatch):

    attempts = {"count": 0}

    def fake_fetch(*args, **kwargs):

        attempts["count"] += 1

        if attempts["count"] == 1:
            raise ConnectionError("模拟网络连接失败")

        return make_market_frame()

    monkeypatch.setattr(
        collector,
        "fetch_stock_daily",
        fake_fetch
    )

    monkeypatch.setattr(
        collector.config,
        "MAX_RETRIES",
        2
    )

    monkeypatch.setattr(
        collector.config,
        "RETRY_BASE_SECONDS",
        0
    )

    monkeypatch.setattr(
        collector.time,
        "sleep",
        lambda seconds: None
    )

    df = collector.fetch_with_retry(
        "600519",
        "20261201",
        "20261202",
        "qfq",
    )

    assert attempts["count"] == 2

    assert not df.empty


def test_save_data_persists_canonical_raw_adjustment(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(
        collector.config,
        "get_adjustment_paths",
        lambda adjust: (tmp_path, None, None),
    )

    def fake_to_parquet(frame, path, index=False, compression=None):
        captured["frame"] = frame.copy()
        Path(path).write_bytes(b"parquet-test-double")

    from pathlib import Path
    monkeypatch.setattr(pd.DataFrame, "to_parquet", fake_to_parquet)

    output = tmp_path / "600519.parquet"
    result = collector.save_data(make_market_frame(), output, "600519", "")

    assert result == 2
    assert captured["frame"]["adjust"].tolist() == ["raw", "raw"]
    assert output.exists()
