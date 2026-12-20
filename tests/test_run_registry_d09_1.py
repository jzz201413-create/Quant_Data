import json

import pytest

import run_registry


def test_new_run_has_canonical_status_and_initial_history(tmp_path):
    record = run_registry.create_run(run_dir=tmp_path)
    assert record["status"] == "RUNNING"
    assert record["status_category"] == "RUNNING"
    assert len(record["status_history"]) == 1
    assert record["status_history"][0]["to_status"] == "RUNNING"


def test_legacy_pipeline_status_is_preserved_and_categorized(tmp_path):
    record = run_registry.create_run(run_dir=tmp_path)
    completed = run_registry.complete_run(
        record["run_id"], "BLOCKED_FIRST_VALIDATION", run_dir=tmp_path
    )
    assert completed["status"] == "BLOCKED_FIRST_VALIDATION"
    assert completed["status_category"] == "BLOCKED"
    assert len(completed["status_history"]) == 2
    assert completed["status_history"][-1]["from_status"] == "RUNNING"
    assert completed["status_history"][-1]["to_status"] == "BLOCKED"


def test_reused_is_success_category_but_legacy_value_remains(tmp_path):
    record = run_registry.create_run(run_dir=tmp_path)
    completed = run_registry.complete_run(record["run_id"], "reused", run_dir=tmp_path)
    assert completed["status"] == "reused"
    assert completed["status_category"] == "SUCCESS"


def test_unknown_legacy_status_is_retained_as_unknown(tmp_path):
    record = run_registry.create_run(run_dir=tmp_path)
    completed = run_registry.complete_run(record["run_id"], "NEW_PIPELINE_RESULT", run_dir=tmp_path)
    assert completed["status"] == "NEW_PIPELINE_RESULT"
    assert completed["status_category"] == "UNKNOWN"


def test_old_record_without_d09_1_fields_remains_readable(tmp_path):
    record = run_registry.create_run(run_dir=tmp_path)
    path = tmp_path / f"{record['run_id']}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.pop("status_category")
    payload.pop("status_history")
    path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = run_registry.load_run(record["run_id"], run_dir=tmp_path)
    assert loaded["status"] == "RUNNING"
    assert loaded["status_category"] == "RUNNING"
    assert loaded["status_history"] == []


def test_invalid_terminal_transition_still_rejected(tmp_path):
    record = run_registry.create_run(run_dir=tmp_path)
    run_registry.complete_run(record["run_id"], "PASS", run_dir=tmp_path)
    with pytest.raises(run_registry.RunAlreadyCompletedError):
        run_registry.complete_run(record["run_id"], "FAILED", run_dir=tmp_path)
