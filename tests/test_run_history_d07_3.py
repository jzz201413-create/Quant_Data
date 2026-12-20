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

# ============================================================
# Test 13: List run history
# ============================================================

def test_list_runs_returns_newest_first(tmp_path):
    first = registry.create_run(
        request={"symbols": ["600000"]},
        run_dir=tmp_path,
    )
    first = registry.complete_run(
        first["run_id"],
        status="PASS",
        result={"processed": 1},
        run_dir=tmp_path,
    )

    second = registry.create_run(
        request={"symbols": ["000001"]},
        run_dir=tmp_path,
    )
    second = registry.complete_run(
        second["run_id"],
        status="WARNING",
        run_dir=tmp_path,
    )

    result = registry.list_runs(run_dir=tmp_path)

    assert result["total"] == 2
    assert result["limit"] == 50
    assert result["offset"] == 0
    assert [item["run_id"] for item in result["runs"]] == [
        second["run_id"],
        first["run_id"],
    ]
    assert result["runs"][0]["status"] == "WARNING"
    assert result["runs"][1]["stage_count"] == 0


def test_list_runs_filters_by_exact_status(tmp_path):
    passed = registry.create_run(run_dir=tmp_path)
    registry.complete_run(passed["run_id"], "PASS", run_dir=tmp_path)

    warning = registry.create_run(run_dir=tmp_path)
    registry.complete_run(warning["run_id"], "WARNING", run_dir=tmp_path)

    result = registry.list_runs(status="PASS", run_dir=tmp_path)

    assert result["total"] == 1
    assert len(result["runs"]) == 1
    assert result["runs"][0]["run_id"] == passed["run_id"]


def test_list_runs_pagination_and_total(tmp_path):
    created = []
    for index in range(5):
        record = registry.create_run(
            request={"index": index},
            run_dir=tmp_path,
        )
        registry.complete_run(record["run_id"], "PASS", run_dir=tmp_path)
        created.append(record["run_id"])

    all_runs = registry.list_runs(limit=10, run_dir=tmp_path)
    page = registry.list_runs(limit=2, offset=1, run_dir=tmp_path)

    assert all_runs["total"] == 5
    assert page["total"] == 5
    assert len(page["runs"]) == 2
    assert [item["run_id"] for item in page["runs"]] == [
        item["run_id"] for item in all_runs["runs"][1:3]
    ]


def test_list_runs_empty_directory(tmp_path):
    result = registry.list_runs(run_dir=tmp_path / "missing")

    assert result == {
        "total": 0,
        "limit": 50,
        "offset": 0,
        "runs": [],
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0},
        {"limit": -1},
        {"limit": True},
        {"limit": 1.5},
        {"offset": -1},
        {"offset": True},
        {"offset": 1.5},
        {"status": ""},
        {"status": 1},
    ],
)
def test_list_runs_rejects_invalid_arguments(tmp_path, kwargs):
    with pytest.raises(ValueError):
        registry.list_runs(run_dir=tmp_path, **kwargs)


def test_list_runs_detects_corrupt_record(tmp_path):
    (tmp_path / "broken.json").write_text(
        "{ broken",
        encoding="utf-8",
    )

    with pytest.raises(registry.RunRecordCorruptError):
        registry.list_runs(run_dir=tmp_path)


def test_list_runs_summary_and_load_run_detail(tmp_path):
    record = registry.create_run(
        request={"symbols": ["600000", "000001"]},
        run_dir=tmp_path,
    )
    registry.update_run(
        record["run_id"],
        updates={
            "stages": [
                {"name": "Coverage Audit", "status": "SUCCESS"},
                {"name": "Staging", "status": "SUCCESS"},
            ],
            "artifacts": {"report": "report.json"},
        },
        run_dir=tmp_path,
    )
    registry.complete_run(
        record["run_id"],
        status="PASS",
        result={"processed_stocks": 2},
        run_dir=tmp_path,
    )

    summary = registry.list_runs(run_dir=tmp_path)["runs"][0]
    detail = registry.load_run(record["run_id"], run_dir=tmp_path)

    assert summary["stage_count"] == 2
    assert "artifacts" not in summary
    assert "result" not in summary
    assert detail["artifacts"]["report"] == "report.json"
    assert detail["result"]["processed_stocks"] == 2

