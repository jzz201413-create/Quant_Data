import json
import os

import pytest

from pathlib import Path

import run_registry as registry


# ============================================================
# Test 01: Create run
# ============================================================

def test_create_run(tmp_path):

    record = registry.create_run(
        request={
            "symbols": ["600000", "000001"],
            "adjustment": "raw",
        },
        run_dir=tmp_path,
    )

    assert record["status"] == "RUNNING"

    assert record["run_id"]

    assert record["started_at"]

    assert record["finished_at"] is None

    assert record["duration_seconds"] is None

    assert record["request"]["adjustment"] == "raw"

    assert record["stages"] == []

    assert record["artifacts"] == {}

    assert record["result"] == {}

    assert record["error"] is None

    record_path = (
        tmp_path / f"{record['run_id']}.json"
    )

    assert record_path.exists()

    loaded = json.loads(
        record_path.read_text(encoding="utf-8")
    )

    assert loaded["run_id"] == record["run_id"]


# ============================================================
# Test 02: Unique run IDs
# ============================================================

def test_run_id_uniqueness(tmp_path):

    first = registry.create_run(
        run_dir=tmp_path,
    )

    second = registry.create_run(
        run_dir=tmp_path,
    )

    assert first["run_id"] != second["run_id"]


# ============================================================
# Test 03: Update run
# ============================================================

def test_update_run(tmp_path):

    record = registry.create_run(
        run_dir=tmp_path,
    )

    run_id = record["run_id"]

    updated = registry.update_run(
        run_id=run_id,
        updates={
            "stages": [
                {
                    "name": "Coverage Audit",
                    "status": "PASS",
                    "duration_seconds": 0.35,
                }
            ],
            "artifacts": {
                "coverage_report": "coverage.json",
            },
        },
        run_dir=tmp_path,
    )

    assert len(updated["stages"]) == 1

    assert updated["stages"][0]["name"] == "Coverage Audit"

    assert updated["artifacts"]["coverage_report"] == "coverage.json"

    loaded = registry.load_run(
        run_id,
        run_dir=tmp_path,
    )

    assert loaded["stages"] == updated["stages"]


# ============================================================
# Test 04: Protected fields
# ============================================================

def test_update_protected_fields_rejected(tmp_path):

    record = registry.create_run(
        run_dir=tmp_path,
    )

    with pytest.raises(ValueError):

        registry.update_run(
            run_id=record["run_id"],
            updates={
                "status": "PASS",
            },
            run_dir=tmp_path,
        )


# ============================================================
# Test 05: Complete run
# ============================================================

def test_complete_run(tmp_path):

    record = registry.create_run(
        request={
            "adjustment": "qfq",
        },
        run_dir=tmp_path,
    )

    completed = registry.complete_run(
        run_id=record["run_id"],
        status="PASS",
        result={
            "processed_stocks": 100,
            "failed_stocks": 0,
        },
        run_dir=tmp_path,
    )

    assert completed["status"] == "PASS"

    assert completed["finished_at"] is not None

    assert completed["duration_seconds"] >= 0

    assert completed["result"]["processed_stocks"] == 100

    loaded = registry.load_run(
        record["run_id"],
        run_dir=tmp_path,
    )

    assert loaded["status"] == "PASS"


# ============================================================
# Test 06: Cannot update completed run
# ============================================================

def test_completed_run_cannot_be_updated(tmp_path):

    record = registry.create_run(
        run_dir=tmp_path,
    )

    registry.complete_run(
        run_id=record["run_id"],
        status="PASS",
        run_dir=tmp_path,
    )

    with pytest.raises(
        registry.RunAlreadyCompletedError
    ):

        registry.update_run(
            run_id=record["run_id"],
            updates={
                "result": {
                    "new_value": 1,
                }
            },
            run_dir=tmp_path,
        )


# ============================================================
# Test 07: Missing run
# ============================================================

def test_load_missing_run(tmp_path):

    result = registry.load_run(
        "missing_run",
        run_dir=tmp_path,
    )

    assert result is None


# ============================================================
# Test 08: Corrupt JSON
# ============================================================

def test_corrupt_json_detection(tmp_path):

    run_id = "corrupt_test"

    path = tmp_path / f"{run_id}.json"

    path.write_text(
        "{ invalid json",
        encoding="utf-8",
    )

    with pytest.raises(
        registry.RunRecordCorruptError
    ):

        registry.load_run(
            run_id,
            run_dir=tmp_path,
        )


# ============================================================
# Test 09: Atomic write failure
# ============================================================

def test_atomic_write_preserves_original_file(
    tmp_path,
    monkeypatch,
):

    record = registry.create_run(
        run_dir=tmp_path,
    )

    run_id = record["run_id"]

    path = tmp_path / f"{run_id}.json"

    original_content = path.read_text(
        encoding="utf-8"
    )

    def fake_replace(source, destination):

        raise OSError("Simulated replace failure")

    monkeypatch.setattr(
        os,
        "replace",
        fake_replace,
    )

    with pytest.raises(OSError):

        registry.update_run(
            run_id=run_id,
            updates={
                "result": {
                    "test": True,
                }
            },
            run_dir=tmp_path,
        )

    # 原文件必须保持不变
    assert path.read_text(
        encoding="utf-8"
    ) == original_content

    # 临时文件必须清理
    temp_files = list(
        tmp_path.glob("*.tmp")
    )

    hidden_temp_files = list(
        tmp_path.glob(".*.tmp")
    )

    assert len(temp_files) == 0

    assert len(hidden_temp_files) == 0


# ============================================================
# Test 10: Non-serializable data
# ============================================================

def test_non_serializable_data_rejected(tmp_path):

    record = registry.create_run(
        run_dir=tmp_path,
    )

    run_id = record["run_id"]

    path = tmp_path / f"{run_id}.json"

    original_content = path.read_text(
        encoding="utf-8"
    )

    with pytest.raises(TypeError):

        registry.update_run(
            run_id=run_id,
            updates={
                "result": {
                    "invalid": {1, 2, 3},
                }
            },
            run_dir=tmp_path,
        )

    # 序列化失败不能破坏原始记录
    assert path.read_text(
        encoding="utf-8"
    ) == original_content


# ============================================================
# Test 11: Complete missing run
# ============================================================

def test_complete_missing_run(tmp_path):

    with pytest.raises(
        registry.RunNotFoundError
    ):

        registry.complete_run(
            run_id="missing_run",
            status="PASS",
            run_dir=tmp_path,
        )


# ============================================================
# Test 12: Cannot complete twice
# ============================================================

def test_cannot_complete_twice(tmp_path):

    record = registry.create_run(
        run_dir=tmp_path,
    )

    run_id = record["run_id"]

    registry.complete_run(
        run_id=run_id,
        status="PASS",
        run_dir=tmp_path,
    )

    with pytest.raises(
        registry.RunAlreadyCompletedError
    ):

        registry.complete_run(
            run_id=run_id,
            status="WARNING",
            run_dir=tmp_path,
        )
