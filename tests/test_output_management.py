from __future__ import annotations

import json
from pathlib import Path

import pytest

from output_management import (
    OutputManager,
    OutputPathError,
    OutputRequest,
    TargetAdapter,
    TargetConversionResult,
    TargetRegistry,
)


class CopyTestAdapter(TargetAdapter):
    target_id = "testcopy"
    display_name = "Test Copy"
    description = "Test adapter"

    def convert(self, source_dir: Path, destination: Path, *, adjustment: str, options: dict):
        destination.mkdir(parents=True, exist_ok=False)
        files = sorted(source_dir.glob("*.parquet"))
        for source in files:
            (destination / source.name).write_bytes(source.read_bytes())
        return TargetConversionResult(
            self.target_id,
            "CONVERTED",
            files=len(files),
            rows=12,
            instruments=len(files),
            dates=4,
            metadata={"test": True, "adjustment": adjustment},
        )


def make_manager(tmp_path: Path):
    source = tmp_path / "canonical"
    source.mkdir()
    (source / "000001.parquet").write_bytes(b"parquet-content-one")
    (source / "000002.parquet").write_bytes(b"parquet-content-two")
    registry = TargetRegistry(include_builtins=False)
    registry.register(CopyTestAdapter())
    manager = OutputManager(
        registry=registry,
        store_path=tmp_path / "Config" / "output_datasets.json",
        output_root=tmp_path / "Exports",
    )
    return manager, source


def test_builtin_target_catalog_contains_qlib_parquet_csv():
    targets = {item["target_id"] for item in TargetRegistry().list_targets()}
    assert targets == {"qlib", "parquet", "csv"}


def test_convert_registers_dataset_and_verifies_fingerprint(tmp_path):
    manager, source = make_manager(tmp_path)
    record = manager.convert(OutputRequest(
        target_id="testcopy",
        source_dir=str(source),
        adjustment="bfq",
        output_path="copy/run-1",
    ))

    assert record["adjustment"] == "raw"
    assert record["file_count"] == 3  # two payloads plus Quant_Data manifest
    assert manager.verify_dataset(record["dataset_id"])["valid"] is True
    assert len(manager.list_datasets(target_id="testcopy")) == 1
    manifest = json.loads(
        (Path(record["output_path"]) / ".quant_data_output.json").read_text(encoding="utf-8")
    )
    assert manifest["target_id"] == "testcopy"
    # Manifest paths use portable POSIX separators, including on Windows.
    assert "\\" not in manifest["source_path"]


def test_tampered_output_is_detected(tmp_path):
    manager, source = make_manager(tmp_path)
    record = manager.convert({
        "target_id": "testcopy",
        "source_dir": str(source),
        "output_path": "copy/tamper",
    })
    (Path(record["output_path"]) / "000001.parquet").write_bytes(b"changed")
    result = manager.verify_dataset(record["dataset_id"])
    assert result["valid"] is False


def test_existing_output_requires_explicit_overwrite_and_registered_outputs_are_immutable(tmp_path):
    manager, source = make_manager(tmp_path)
    request = OutputRequest("testcopy", str(source), output_path="copy/existing")
    original = manager.convert(request)
    repeated = manager.convert(request)
    assert repeated["dataset_id"] == original["dataset_id"]
    with pytest.raises(OutputPathError, match="immutable"):
        manager.convert(OutputRequest(
            "testcopy", str(source), output_path="copy/existing", overwrite=True
        ))
    assert manager.verify_dataset(original["dataset_id"])["valid"] is True

    orphan = tmp_path / "Exports" / "copy" / "orphan"
    orphan.mkdir(parents=True)
    (orphan / "old.txt").write_text("orphan", encoding="utf-8")
    replaced = manager.convert(OutputRequest(
        "testcopy", str(source), output_path="copy/orphan", overwrite=True
    ))
    assert manager.verify_dataset(replaced["dataset_id"])["valid"] is True


def test_output_path_cannot_escape_output_root(tmp_path):
    manager, source = make_manager(tmp_path)
    with pytest.raises(OutputPathError, match="inside configured output root"):
        manager.convert(OutputRequest(
            "testcopy", str(source), output_path=str(tmp_path / "outside")
        ))


def test_output_and_source_directories_cannot_overlap(tmp_path):
    manager, _ = make_manager(tmp_path)
    source = tmp_path / "Exports" / "input"
    source.mkdir(parents=True)
    (source / "000001.parquet").write_bytes(b"source")
    with pytest.raises(OutputPathError, match="inside the source directory"):
        manager.convert(OutputRequest(
            "testcopy", str(source), output_path=str(source / "converted")
        ))


def test_unknown_target_fails_before_conversion(tmp_path):
    manager, source = make_manager(tmp_path)
    with pytest.raises(KeyError):
        manager.convert(OutputRequest("missing", str(source)))


def test_source_fingerprint_changes_when_content_changes(tmp_path):
    manager, source = make_manager(tmp_path)
    first = manager.convert(OutputRequest("testcopy", str(source), output_path="copy/first"))
    (source / "000001.parquet").write_bytes(b"updated source")
    second = manager.convert(OutputRequest("testcopy", str(source), output_path="copy/second"))
    assert first["source_fingerprint"] != second["source_fingerprint"]


def test_request_normalizes_adjustment_and_rejects_invalid_value():
    assert OutputRequest("testcopy", "source", adjustment="BFQ").adjustment == "raw"
    with pytest.raises(ValueError, match="adjustment"):
        OutputRequest("testcopy", "source", adjustment="split")


def test_builtin_parquet_adapter_copies_source_files(tmp_path):
    from output_management import ParquetTargetAdapter

    source = tmp_path / "source"
    source.mkdir()
    (source / "000001.parquet").write_bytes(b"payload")
    destination = tmp_path / "staging"
    result = ParquetTargetAdapter().convert(
        source, destination, adjustment="raw", options={}
    )
    assert result.files == 1
    assert (destination / "000001.parquet").read_bytes() == b"payload"


def test_builtin_csv_adapter_exports_one_file_per_instrument(tmp_path, monkeypatch):
    import pandas as pd
    from output_management import CsvTargetAdapter

    source = tmp_path / "source"
    source.mkdir()
    (source / "000001.parquet").write_bytes(b"placeholder")
    (source / "000002.parquet").write_bytes(b"placeholder")
    monkeypatch.setattr(
        pd,
        "read_parquet",
        lambda path: pd.DataFrame({"trade_date": ["2026-01-02"], "close": [10.5]}),
    )
    destination = tmp_path / "staging"
    result = CsvTargetAdapter().convert(
        source, destination, adjustment="qfq", options={}
    )
    assert result.files == 2
    assert result.rows == 2
    assert sorted(path.name for path in destination.glob("*.csv")) == [
        "000001.csv", "000002.csv"
    ]


def test_qlib_adapter_delegates_to_existing_converter(tmp_path, monkeypatch):
    import json
    import types
    import qlib_converter
    from output_management import QlibTargetAdapter

    source = tmp_path / "source"
    source.mkdir()
    (source / "000001.parquet").write_bytes(b"placeholder")

    def fake_convert(source_dir, destination, layer, force=False):
        destination.mkdir(parents=True)
        (destination / ".qlib_converter_manifest.json").write_text(
            json.dumps({"rows": 5, "source_files": 1, "calendar_days": 5}),
            encoding="utf-8",
        )
        return types.SimpleNamespace(status="converted")

    monkeypatch.setattr(qlib_converter, "convert_source", fake_convert)
    destination = tmp_path / "staging"
    result = QlibTargetAdapter().convert(
        source, destination, adjustment="raw", options={}
    )
    assert result.target_id == "qlib"
    assert result.rows == 5
    assert result.metadata["layer"] == "bfq"


def test_same_destination_conversions_are_serialized(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    manager, source = make_manager(tmp_path)
    request = OutputRequest("testcopy", str(source), output_path="copy/shared")

    def run():
        try:
            return manager.convert(request)["dataset_id"]
        except OutputPathError:
            return "EXISTS"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))

    assert len(set(results)) == 1
    assert results[0] != "EXISTS"
    assert len(manager.list_datasets()) == 1


def test_repeated_conversion_of_same_registered_dataset_is_idempotent(tmp_path):
    manager, source = make_manager(tmp_path)
    request = OutputRequest("testcopy", str(source), output_path="copy/idempotent")
    first = manager.convert(request)
    second = manager.convert(request)
    assert first["dataset_id"] == second["dataset_id"]
    assert len(manager.list_datasets()) == 1
