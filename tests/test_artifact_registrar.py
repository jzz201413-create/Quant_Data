from pathlib import Path

import pandas as pd
import pytest

from artifact_registrar import (
    ArtifactRegistrar, ParquetValidationError, RunNotActiveError,
)
from artifact_registry import ArtifactRegistry


class FakeRunRegistry:
    def __init__(self):
        self.records = {}

    def load_run(self, run_id):
        return self.records.get(run_id)


def make_registrar(tmp_path):
    runs = FakeRunRegistry()
    registry = ArtifactRegistry(tmp_path / "registry")
    registrar = ArtifactRegistrar(
        registry=registry, run_registry_module=runs, project_root=tmp_path
    )
    return registrar, registry, runs


def test_register_stock_daily_creates_artifact_version_and_association(tmp_path, monkeypatch):
    registrar, registry, runs = make_registrar(tmp_path)
    runs.records["run-1"] = {"run_id": "run-1", "status": "RUNNING"}
    path = tmp_path / "Data/Raw/Stock_Daily/000001.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fake parquet bytes")
    monkeypatch.setattr(pd, "read_parquet", lambda _: pd.DataFrame({
        "symbol": ["000001", "000001"],
        "trade_date": pd.to_datetime(["2026-01-02", "2026-01-05"]),
        "close": [10.0, 10.5],
    }))

    result = registrar.register_stock_daily(
        run_id="run-1", symbol="000001", adjustment="raw", file_path=path,
        provider="akshare", source_api="stock_zh_a_hist_tx",
    )

    assert result["status"] == "REGISTERED"
    assert result["row_count"] == 2
    assert result["min_trade_date"] == "2026-01-02"
    assert result["max_trade_date"] == "2026-01-05"
    assert len(registry.list_versions(result["artifact_id"])) == 1
    assert len(registry.list_run_associations("run-1")) == 1


def test_same_file_is_idempotent_across_runs(tmp_path, monkeypatch):
    registrar, registry, runs = make_registrar(tmp_path)
    path = tmp_path / "Data/Raw/Stock_Daily/000001.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"same bytes")
    monkeypatch.setattr(pd, "read_parquet", lambda _: pd.DataFrame({
        "symbol": ["000001"], "trade_date": pd.to_datetime(["2026-01-02"]),
    }))
    outputs = []
    for run_id in ("run-a", "run-b"):
        runs.records[run_id] = {"run_id": run_id, "status": "RUNNING"}
        outputs.append(registrar.register_stock_daily(
            run_id=run_id, symbol="000001", adjustment="raw", file_path=path,
        ))
    assert outputs[0]["version_id"] == outputs[1]["version_id"]
    assert len(registry.list_versions(outputs[0]["artifact_id"])) == 1
    assert len(registry.list_run_associations("run-a")) == 1
    assert len(registry.list_run_associations("run-b")) == 1


def test_registration_rejects_missing_or_completed_run(tmp_path):
    registrar, _, runs = make_registrar(tmp_path)
    with pytest.raises(RunNotActiveError):
        registrar._assert_run_active("missing")
    runs.records["done"] = {"run_id": "done", "status": "PASS"}
    with pytest.raises(RunNotActiveError):
        registrar._assert_run_active("done")


def test_registration_rejects_empty_or_invalid_parquet(tmp_path, monkeypatch):
    registrar, _, runs = make_registrar(tmp_path)
    runs.records["run-1"] = {"run_id": "run-1", "status": "RUNNING"}
    path = tmp_path / "Data/Raw/Stock_Daily/000001.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not empty")
    monkeypatch.setattr(pd, "read_parquet", lambda _: pd.DataFrame())
    with pytest.raises(ParquetValidationError):
        registrar.register_stock_daily(
            run_id="run-1", symbol="000001", adjustment="raw", file_path=path,
        )


def test_registration_requires_file_inside_project_root(tmp_path, monkeypatch):
    registrar, _, runs = make_registrar(tmp_path)
    runs.records["run-1"] = {"run_id": "run-1", "status": "RUNNING"}
    external = tmp_path.parent / "outside.parquet"
    external.write_bytes(b"fake")
    monkeypatch.setattr(pd, "read_parquet", lambda _: pd.DataFrame({
        "symbol": ["000001"], "trade_date": pd.to_datetime(["2026-01-02"]),
    }))
    from artifact_registrar import ArtifactRegistrarError
    with pytest.raises(ArtifactRegistrarError):
        registrar.register_stock_daily(
            run_id="run-1", symbol="000001", adjustment="raw", file_path=external,
        )
    external.unlink()
