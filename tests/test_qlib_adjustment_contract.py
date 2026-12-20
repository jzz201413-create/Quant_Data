from __future__ import annotations

import pandas as pd
import pytest

import qlib_converter


def _frame(adjust=None):
    data = {
        "trade_date": ["2024-01-02"], "symbol": ["000001"],
        "open": [10.0], "high": [11.0], "low": [9.0],
        "close": [10.5], "volume": [100.0],
    }
    if adjust is not None:
        data["adjust"] = [adjust]
    return pd.DataFrame(data)


def test_qlib_conversion_accepts_legacy_raw_without_adjustment_marker(monkeypatch, tmp_path):
    monkeypatch.setattr(pd, "read_parquet", lambda _: _frame())
    path = tmp_path / "000001.parquet"
    frame = qlib_converter._read_and_validate(path, "bfq")
    assert frame["adjust"].eq("raw").all()


@pytest.mark.parametrize("layer", ["qfq", "hfq"])
def test_qlib_conversion_requires_marker_for_adjusted_legacy_data(monkeypatch, tmp_path, layer):
    monkeypatch.setattr(pd, "read_parquet", lambda _: _frame())
    path = tmp_path / "000001.parquet"
    with pytest.raises(qlib_converter.ConversionError, match="missing required adjustment marker"):
        qlib_converter._read_and_validate(path, layer)


@pytest.mark.parametrize("actual,layer", [("raw", "bfq"), ("qfq", "qfq"), ("hfq", "hfq")])
def test_qlib_conversion_accepts_matching_adjustment_marker(monkeypatch, tmp_path, actual, layer):
    monkeypatch.setattr(pd, "read_parquet", lambda _: _frame(actual))
    frame = qlib_converter._read_and_validate(tmp_path / "000001.parquet", layer)
    assert frame["adjust"].eq(actual).all()


def test_qlib_conversion_rejects_mislabeled_adjustment_layer(monkeypatch, tmp_path):
    monkeypatch.setattr(pd, "read_parquet", lambda _: _frame("raw"))
    with pytest.raises(qlib_converter.ConversionError, match="adjustment marker mismatch"):
        qlib_converter._read_and_validate(tmp_path / "000001.parquet", "qfq")
