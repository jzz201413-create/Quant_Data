from datetime import date

import pandas as pd
import pytest

from providers.base import (
    CalendarProvider,
    MarketDataProvider,
    MetadataProvider,
    UniverseProvider,
)
from providers.models import (
    MARKET_DAILY_COLUMNS,
    StockMetadata,
    StockRecord,
    validate_market_daily_frame,
)


def test_provider_interfaces_are_abstract():
    for interface in (
        MarketDataProvider,
        UniverseProvider,
        CalendarProvider,
        MetadataProvider,
    ):
        with pytest.raises(TypeError):
            interface()


def test_stock_record_to_dict_preserves_extra_fields():
    record = StockRecord(
        symbol="000001",
        name="平安银行",
        exchange="SZSE",
        extra={"universe_mode": "custom"},
    )
    assert record.to_dict()["symbol"] == "000001"
    assert record.to_dict()["universe_mode"] == "custom"


def test_stock_metadata_contract():
    item = StockMetadata(
        symbol="600000",
        list_date=date(1999, 11, 10),
    )
    assert item.symbol == "600000"
    assert item.delist_date is None


def test_market_frame_validation_normalizes_and_sorts():
    frame = pd.DataFrame(
        [
            ["2024-01-03", "000001", 10, 11, 9, 10.5, 100, 1000, "raw"],
            ["2024-01-02", "000001", 9, 10, 8, 9.5, 90, 900, "raw"],
        ],
        columns=MARKET_DAILY_COLUMNS,
    )
    result = validate_market_daily_frame(
        frame,
        requested_symbol="000001",
        requested_adjust="raw",
    )
    assert result["trade_date"].is_monotonic_increasing
    assert len(result) == 2


def test_market_frame_rejects_missing_canonical_columns():
    with pytest.raises(ValueError, match="missing canonical columns"):
        validate_market_daily_frame(pd.DataFrame({"trade_date": []}))


def test_market_frame_rejects_wrong_symbol():
    frame = pd.DataFrame(
        [["2024-01-02", "600000", 9, 10, 8, 9.5, 90, 900, "raw"]],
        columns=MARKET_DAILY_COLUMNS,
    )
    with pytest.raises(ValueError, match="other than requested"):
        validate_market_daily_frame(frame, requested_symbol="000001")


def test_market_frame_rejects_invalid_date():
    frame = pd.DataFrame(
        [["not-a-date", "000001", 9, 10, 8, 9.5, 90, 900, "raw"]],
        columns=MARKET_DAILY_COLUMNS,
    )
    with pytest.raises(ValueError, match="invalid or missing"):
        validate_market_daily_frame(frame)
