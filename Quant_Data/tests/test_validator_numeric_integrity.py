"""Offline regressions for the real validator and standalone conversion entry."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
import pytest
import validator
import qlib_converter
import pipeline_registry


def _bars(**changes):
    row = dict(trade_date="2026-01-05", symbol="600000",
               open=10.0, high=11.0, low=9.0, close=10.5,
               volume=1000.0, amount=10000.0)
    row.update(changes)
    return pd.DataFrame([row])


def _source(tmp_path, **changes):
    source = tmp_path / "source"
    source.mkdir()
    _bars(**changes).to_parquet(source / "600000.parquet", index=False)
    return source


@pytest.mark.parametrize(
    "layer,field,value,category",
    [
        ("Raw", "high", np.inf, "invalid_price_value"),
        ("QFQ", "low", -np.inf, "invalid_price_value"),
        ("Raw", "close", np.nan, "invalid_price_value"),
        ("Raw", "volume", np.inf, "invalid_volume_value"),
        ("Raw", "volume", -np.inf, "invalid_volume_value"),
        ("Raw", "volume", np.nan, "invalid_volume_value"),
        ("Raw", "volume", -1.0, "negative_volume"),
        ("Raw", "amount", np.inf, "invalid_amount_value"),
        ("Raw", "amount", -np.inf, "invalid_amount_value"),
        ("Raw", "amount", -1.0, "negative_amount"),
    ],
)
def test_validator_reports_invalid_numbers(tmp_path, monkeypatch, layer, field, value, category):
    source = _source(tmp_path, **{field: value})
    # Existing dataset validator allows price-only reports and nullable amount,
    # but when a definite malformed market value is present it must audit it.
    monkeypatch.setattr(validator.config, "DATABASE_PATH", tmp_path / "absent.duckdb")
    _, _, issues = validator.run_audit({layer: source}, database_path=tmp_path / "absent.duckdb")
    selected = issues[issues["category"] == category]
    assert len(selected) == 1
    assert selected.iloc[0]["severity"] == "error"
    assert selected.iloc[0]["count"] == 1


@pytest.mark.parametrize(
    "layer,field,value",
    [("bfq","volume",np.inf),("bfq","volume",-np.inf),
     ("bfq","high",np.inf),("qfq","low",-np.inf),
     ("bfq","volume",np.nan),("bfq","volume",-1.0),
     ("bfq","amount",np.inf),("bfq","amount",-np.inf),("bfq","amount",-1.0)],
)
def test_converter_rejects_invalid_numbers_before_publish(tmp_path, layer, field, value):
    source = _source(tmp_path, adjust='raw' if layer == 'bfq' else layer, **{field: value})
    output = tmp_path / "provider"
    with pytest.raises(qlib_converter.ConversionError):
        qlib_converter.convert_source(source, output, layer)
    assert not output.exists()


@pytest.mark.parametrize("amount", [0.0, np.nan])
def test_zero_volume_and_nullable_amount_remain_valid(tmp_path, amount):
    source = _source(tmp_path, volume=0.0, amount=amount)
    _,_,issues,_,_=validator.audit_dataset("Raw",source)
    assert not [x for x in issues if x["severity"]=="error"]
    result=qlib_converter.convert_source(source,tmp_path/"provider","bfq")
    assert result.status=="converted"


def test_finite_negative_qfq_keeps_existing_semantics(tmp_path):
    source=_source(tmp_path,adjust='qfq',open=-2.0,high=-1.0,low=-3.0,close=-1.5)
    _,_,issues,_,_=validator.audit_dataset("QFQ",source)
    assert [x["category"] for x in issues if x["severity"]=="warning"]==["negative_price"]
    assert not [x for x in issues if x["severity"]=="error"]
    frame=qlib_converter._read_and_validate(source/"600000.parquet","qfq")
    assert frame.close.iloc[0]==-1.5


def test_legacy_converter_manifest_forces_revalidation(tmp_path):
    source=_source(tmp_path)
    output=tmp_path/"provider"
    qlib_converter.convert_source(source,output,"bfq")
    manifest=output/".qlib_converter_manifest.json"
    obj=json.loads(manifest.read_text(encoding="utf8"))
    obj.pop("validation_version",None)
    manifest.write_text(json.dumps(obj),encoding="utf8")
    result=qlib_converter.convert_source(source,output,"bfq")
    assert result.status=="converted"


def test_pipeline_registry_rejects_manifest_without_validation_version(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline_registry,"validate_qlib_provider",lambda _: (True,"ok"))
    pipeline_registry.write_manifest(tmp_path,{"pool_fingerprint":"test"})
    ok,reasons=pipeline_registry.can_reuse(tmp_path,{"pool_fingerprint":"test","validation_version":2})
    assert not ok and any("validation_version" in x for x in reasons)
