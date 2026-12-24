
import json
import struct
from pathlib import Path

import numpy as np
import pytest

from artifact_registry import ArtifactRegistry
from artifact_registrar import ArtifactRegistrar, ArtifactRegistrarError


class FakeRunRegistry:
    def __init__(self):
        self.record = {
            "run_id": "run-d084-test",
            "status": "RUNNING",
            "artifacts": {},
        }

    def load_run(self, run_id):
        return self.record if run_id == self.record["run_id"] else None

    def update_run(self, run_id, updates, run_dir=None):
        assert run_id == self.record["run_id"]
        self.record.update(updates)
        return self.record


def _write_qlib_provider(root: Path):
    (root / "calendars").mkdir(parents=True)
    (root / "instruments").mkdir()
    feature_dir = root / "features" / "sz000001"
    feature_dir.mkdir(parents=True)

    (root / "calendars" / "day.txt").write_text(
        "2026-01-02\n2026-01-05\n", encoding="utf-8"
    )
    (root / "instruments" / "all.txt").write_text(
        "SZ000001\t2026-01-02\t2026-01-05\n", encoding="utf-8"
    )
    # Qlib binary layout: float32 start index followed by two observations.
    for name in ("open", "close", "volume"):
        np.asarray([0.0, 10.0, 11.0], dtype="<f4").tofile(
            feature_dir / f"{name}.day.bin"
        )

    pipeline_manifest = {
        "pool_fingerprint": "a" * 64,
        "start_date": "2026-01-02",
        "end_date": "2026-01-05",
        "adjust": "",
        "frequency": "day",
        "gap_policy": "per_security_history",
    }
    converter_manifest = {
        "layer": "bfq",
        "fingerprint": "b" * 64,
        "source_files": 1,
        "rows": 2,
        "calendar_days": 2,
        "source_audit": [{
            "file": "000001.parquet",
            "symbol": "000001",
            "instrument": "sz000001",
            "rows": 2,
            "start_date": "2026-01-02",
            "end_date": "2026-01-05",
            "fields": ["open", "close", "volume"],
        }],
    }
    (root / ".pipeline_manifest.json").write_text(
        json.dumps(pipeline_manifest), encoding="utf-8"
    )
    (root / ".qlib_converter_manifest.json").write_text(
        json.dumps(converter_manifest), encoding="utf-8"
    )


def test_register_qlib_dataset_creates_version_and_lineage(tmp_path, monkeypatch):
    project = tmp_path
    source_dir = project / "Data" / "Raw" / "Stock_Daily"
    source_dir.mkdir(parents=True)
    source_file = source_dir / "000001.parquet"
    source_file.write_bytes(b"test-parquet-bytes")

    provider_dir = (
        project / "data" / "Qlib" / "pipeline" / "bfq" / ("a" * 64)
    )
    provider_dir.mkdir(parents=True)
    _write_qlib_provider(provider_dir)

    fake_runs = FakeRunRegistry()
    registry = ArtifactRegistry(project / "Artifact_Registry")
    registrar = ArtifactRegistrar(
        registry=registry,
        run_registry_module=fake_runs,
        project_root=project,
    )
    monkeypatch.setattr(
        registrar,
        "_inspect_parquet",
        lambda path, symbol: (
            None,
            {
                "row_count": 2,
                "min_trade_date": "2026-01-02",
                "max_trade_date": "2026-01-05",
                "columns": ["trade_date", "symbol", "open", "close", "volume"],
                "dtypes": {"trade_date": "datetime64[ns]", "symbol": "object"},
            },
        ),
    )

    result = registrar.register_qlib_dataset(
        run_id="run-d084-test",
        provider_dir=provider_dir,
        source_dir=source_dir,
        adjustment="raw",
        frequency="1d",
        pool_fingerprint="a" * 64,
        pipeline_parameters={"start_date": "2026-01-02", "end_date": "2026-01-05"},
        market_provider="akshare",
        market_source_api="stock_zh_a_hist_tx",
    )

    assert result["source_count"] == 1
    assert len(result["lineage_ids"]) == 1
    assert result["role"] == "produced"
    assert registry.get_version(result["version_id"]).provider == "qlib"
    assert len(registry.list_run_associations("run-d084-test")) == 2

    parent_version = result["source_versions"][0]
    edges = registry.list_lineage(parent_version)
    assert len(edges) == 1
    assert edges[0].child_version_id == result["version_id"]
    assert edges[0].transformation == "validate_clean_convert_to_qlib"

    artifacts = fake_runs.record["artifacts"]
    assert len(artifacts["consumed"]) == 1
    assert len(artifacts["produced"]) == 1
    assert len(artifacts["lineage"]) == 1


def test_register_qlib_dataset_is_idempotent_within_run(tmp_path, monkeypatch):
    project = tmp_path
    source_dir = project / "Data" / "Raw" / "Stock_Daily"
    source_dir.mkdir(parents=True)
    (source_dir / "000001.parquet").write_bytes(b"test-parquet-bytes")

    provider_dir = project / "data" / "Qlib" / "pipeline" / "bfq" / ("a" * 64)
    provider_dir.mkdir(parents=True)
    _write_qlib_provider(provider_dir)

    fake_runs = FakeRunRegistry()
    registry = ArtifactRegistry(project / "Artifact_Registry")
    registrar = ArtifactRegistrar(
        registry=registry,
        run_registry_module=fake_runs,
        project_root=project,
    )
    monkeypatch.setattr(
        registrar,
        "_inspect_parquet",
        lambda path, symbol: (
            None,
            {
                "row_count": 2,
                "min_trade_date": "2026-01-02",
                "max_trade_date": "2026-01-05",
                "columns": ["trade_date", "symbol", "open", "close", "volume"],
                "dtypes": {"trade_date": "datetime64[ns]", "symbol": "object"},
            },
        ),
    )
    kwargs = dict(
        run_id="run-d084-test",
        provider_dir=provider_dir,
        source_dir=source_dir,
        adjustment="raw",
        frequency="1d",
        pool_fingerprint="a" * 64,
        pipeline_parameters={"start_date": "2026-01-02", "end_date": "2026-01-05"},
        market_provider="akshare",
        market_source_api="stock_zh_a_hist_tx",
    )

    first = registrar.register_qlib_dataset(**kwargs)
    second = registrar.register_qlib_dataset(**kwargs)

    assert first["version_id"] == second["version_id"]
    assert first["lineage_ids"] == second["lineage_ids"]
    assert len(list(registry.versions_dir.glob("*.json"))) == 2
    assert len(list(registry.lineage_dir.glob("*.json"))) == 1
    assert len(registry.list_run_associations("run-d084-test")) == 2
    assert len(fake_runs.record["artifacts"]["lineage"]) == 1


def test_register_qlib_dataset_rejects_invalid_provider(tmp_path):
    project = tmp_path
    source_dir = project / "Data"
    source_dir.mkdir()
    provider_dir = project / "bad-provider"
    provider_dir.mkdir()
    fake_runs = FakeRunRegistry()
    registrar = ArtifactRegistrar(
        registry=ArtifactRegistry(project / "Artifact_Registry"),
        run_registry_module=fake_runs,
        project_root=project,
    )

    with pytest.raises(ArtifactRegistrarError, match="Qlib Provider 验证失败"):
        registrar.register_qlib_dataset(
            run_id="run-d084-test",
            provider_dir=provider_dir,
            source_dir=source_dir,
            adjustment="raw",
            pool_fingerprint="a" * 64,
        )


def test_multiple_source_versions_converge_on_one_qlib_dataset(tmp_path, monkeypatch):
    project = tmp_path
    source_dir = project / "Data" / "Raw" / "Stock_Daily"
    source_dir.mkdir(parents=True)
    (source_dir / "000001.parquet").write_bytes(b"source-one")
    (source_dir / "600000.parquet").write_bytes(b"source-two")

    provider_dir = project / "data" / "Qlib" / "pipeline" / "bfq" / ("c" * 64)
    (provider_dir / "calendars").mkdir(parents=True)
    (provider_dir / "instruments").mkdir()
    for instrument in ("sz000001", "sh600000"):
        feature_dir = provider_dir / "features" / instrument
        feature_dir.mkdir(parents=True)
        for name in ("open", "close", "volume"):
            np.asarray([0.0, 10.0, 11.0], dtype="<f4").tofile(
                feature_dir / f"{name}.day.bin"
            )
    (provider_dir / "calendars" / "day.txt").write_text(
        "2026-01-02\n2026-01-05\n", encoding="utf-8"
    )
    (provider_dir / "instruments" / "all.txt").write_text(
        "SZ000001\t2026-01-02\t2026-01-05\n"
        "SH600000\t2026-01-02\t2026-01-05\n",
        encoding="utf-8",
    )
    pipeline_manifest = {
        "pool_fingerprint": "c" * 64,
        "start_date": "2026-01-02",
        "end_date": "2026-01-05",
        "adjust": "",
        "frequency": "day",
        "gap_policy": "per_security_history",
    }
    converter_manifest = {
        "layer": "bfq",
        "fingerprint": "d" * 64,
        "source_files": 2,
        "rows": 4,
        "calendar_days": 2,
        "source_audit": [
            {
                "file": "000001.parquet", "symbol": "000001",
                "rows": 2, "start_date": "2026-01-02", "end_date": "2026-01-05",
            },
            {
                "file": "600000.parquet", "symbol": "600000",
                "rows": 2, "start_date": "2026-01-02", "end_date": "2026-01-05",
            },
        ],
    }
    (provider_dir / ".pipeline_manifest.json").write_text(
        json.dumps(pipeline_manifest), encoding="utf-8"
    )
    (provider_dir / ".qlib_converter_manifest.json").write_text(
        json.dumps(converter_manifest), encoding="utf-8"
    )

    fake_runs = FakeRunRegistry()
    registry = ArtifactRegistry(project / "Artifact_Registry")
    registrar = ArtifactRegistrar(
        registry=registry, run_registry_module=fake_runs, project_root=project
    )
    monkeypatch.setattr(
        registrar,
        "_inspect_parquet",
        lambda path, symbol: (
            None,
            {
                "row_count": 2,
                "min_trade_date": "2026-01-02",
                "max_trade_date": "2026-01-05",
                "columns": ["trade_date", "symbol", "open", "close", "volume"],
                "dtypes": {"trade_date": "datetime64[ns]", "symbol": "object"},
            },
        ),
    )

    result = registrar.register_qlib_dataset(
        run_id="run-d084-test",
        provider_dir=provider_dir,
        source_dir=source_dir,
        adjustment="raw",
        frequency="1d",
        pool_fingerprint="c" * 64,
        market_provider="akshare",
        market_source_api="stock_zh_a_hist_tx",
    )

    assert result["source_count"] == 2
    assert len(result["lineage_ids"]) == 2
    assert len(registry.list_run_associations("run-d084-test")) == 3
    assert len(registry.list_lineage(result["source_versions"][0])) == 1
    assert len(registry.list_lineage(result["source_versions"][1])) == 1
