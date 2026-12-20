from datetime import date

import pandas as pd
import pytest

from providers.models import (
    CANONICAL_MARKET_DAILY_COLUMNS,
    MARKET_DAILY_FIELD_SPECS,
    MARKET_DAILY_PRIMARY_KEY,
    MARKET_DAILY_SCHEMA_VERSION,
    OPTIONAL_MARKET_DAILY_COLUMNS,
    normalize_adjustment,
    normalize_symbol,
    validate_market_daily_frame,
)


def base_frame(**overrides):
    data = {
        "trade_date": ["2026-12-18"],
        "symbol": ["1"],
        "open": [10],
        "high": [11],
        "low": [9],
        "close": [10.5],
        "volume": [1000],
        "amount": [10500],
        "adjust": [""],
    }
    data.update(overrides)
    return pd.DataFrame(data)


def test_contract_is_versioned_and_declares_primary_key_and_fields():
    assert MARKET_DAILY_SCHEMA_VERSION == "1.0.0"
    assert MARKET_DAILY_PRIMARY_KEY == ("symbol", "trade_date")
    assert {item.name for item in MARKET_DAILY_FIELD_SPECS} == set(
        CANONICAL_MARKET_DAILY_COLUMNS
    )


def test_legacy_adjustment_aliases_normalize_to_canonical_values():
    assert normalize_adjustment("") == "raw"
    assert normalize_adjustment("bfq") == "raw"
    assert normalize_adjustment("QFQ") == "qfq"
    assert normalize_adjustment("hfq") == "hfq"
    with pytest.raises(ValueError, match="Unsupported adjustment"):
        normalize_adjustment("split-adjusted")


def test_symbol_normalization_is_six_digit_and_rejects_invalid_values():
    assert normalize_symbol("1") == "000001"
    assert normalize_symbol("600000.0") == "600000"
    with pytest.raises(ValueError):
        normalize_symbol("SH600000")


def test_contract_materializes_optional_columns_and_normalizes_types():
    result = validate_market_daily_frame(
        base_frame(), requested_symbol="000001", requested_adjust="raw"
    )
    assert tuple(result.columns) == CANONICAL_MARKET_DAILY_COLUMNS
    assert result.loc[0, "symbol"] == "000001"
    assert result.loc[0, "adjust"] == "raw"
    assert result.loc[0, "trade_date"] == pd.Timestamp("2026-12-18")
    assert result.loc[0, "open"] == 10.0
    assert all(column in result for column in OPTIONAL_MARKET_DAILY_COLUMNS)
    assert result.loc[0, "amplitude"] is pd.NA or pd.isna(result.loc[0, "amplitude"])


def test_contract_rejects_duplicate_primary_keys():
    frame = pd.concat([base_frame(), base_frame()], ignore_index=True)
    with pytest.raises(ValueError, match="duplicate primary keys"):
        validate_market_daily_frame(frame)


def test_contract_rejects_invalid_adjustment_and_symbol_mismatch():
    with pytest.raises(ValueError, match="adjust contains an invalid value"):
        validate_market_daily_frame(base_frame(adjust=["unknown"]))

    with pytest.raises(ValueError, match="other than requested"):
        validate_market_daily_frame(base_frame(), requested_symbol="600000")


def test_empty_frame_requires_required_columns_but_gets_optional_columns():
    empty = pd.DataFrame(columns=[
        "trade_date", "symbol", "open", "high", "low", "close",
        "volume", "amount", "adjust",
    ])
    result = validate_market_daily_frame(empty)
    assert result.empty
    assert tuple(result.columns) == CANONICAL_MARKET_DAILY_COLUMNS

    with pytest.raises(ValueError, match="missing canonical columns"):
        validate_market_daily_frame(pd.DataFrame())


def test_contract_rejects_mixed_adjustment_layers_and_null_adjustment():
    mixed = pd.concat([
        base_frame(adjust=["raw"]),
        base_frame(trade_date=["2026-12-19"], adjust=["qfq"]),
    ], ignore_index=True)
    with pytest.raises(ValueError, match="exactly one adjustment layer"):
        validate_market_daily_frame(mixed)

    with pytest.raises(ValueError, match="cannot be null"):
        normalize_adjustment(None)


def test_empty_contract_has_stable_dtypes():
    empty = pd.DataFrame(columns=[
        "trade_date", "symbol", "open", "high", "low", "close",
        "volume", "amount", "adjust",
    ])
    result = validate_market_daily_frame(empty)
    assert pd.api.types.is_datetime64_any_dtype(result["trade_date"])
    assert str(result["symbol"].dtype) == "string"
    assert str(result["adjust"].dtype) == "string"
    assert all(result[column].dtype == "float64" for column in (
        "open", "high", "low", "close", "volume", "amount",
        *OPTIONAL_MARKET_DAILY_COLUMNS,
    ))
