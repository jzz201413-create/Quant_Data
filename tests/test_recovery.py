import json
from pathlib import Path

import pytest

from execution import (
    RecoveryAction, RecoveryManager, RetryPolicy, StageContext,
    StageOrchestrator, StageSpec,
)


def test_retry_policy_validation_and_backoff():
    policy = RetryPolicy(max_retries=3, delay_seconds=0.5,
                         backoff_multiplier=2, max_delay_seconds=1.5)
    assert policy.allows(ValueError("x"), 1)
    assert policy.allows(ValueError("x"), 3)
    assert not policy.allows(ValueError("x"), 4)
    assert policy.delay_for(1) == 0.5
    assert policy.delay_for(2) == 1.0
    assert policy.delay_for(3) == 1.5
    with pytest.raises(ValueError):
        RetryPolicy(max_retries=-1)


def test_retry_policy_exception_filter():
    policy = RetryPolicy(max_retries=2, exception_types=(TimeoutError,))
    assert policy.allows(TimeoutError(), 1)
    assert not policy.allows(ValueError(), 1)


def test_orchestrator_retries_then_succeeds(tmp_path):
    calls = {"n": 0}
    def action(ctx):
        calls["n"] += 1
        if calls["n"] < 3:
            raise TimeoutError("temporary")
        return {"ok": True}

    orchestrator = StageOrchestrator(run_id="retry-run")
    orchestrator.register(StageSpec(
        "download", action,
        retry_policy=RetryPolicy(max_retries=2, exception_types=(TimeoutError,)),
    ))
    outcomes = orchestrator.execute_all(StageContext(run_id="retry-run"))
    assert outcomes["download"].successful
    assert calls["n"] == 3
    records = [r for r in orchestrator.records if r["name"] == "download"]
    assert [r["status"] for r in records] == ["FAILED", "FAILED", "SUCCESS"]
    assert [r["metadata"]["attempt"] for r in records] == [1, 2, 3]


def test_orchestrator_stops_after_retry_budget_exhausted():
    calls = {"n": 0}
    def action(ctx):
        calls["n"] += 1
        raise TimeoutError("still down")
    orchestrator = StageOrchestrator(run_id="fail-run")
    orchestrator.register(StageSpec("download", action,
                                    retry_policy=RetryPolicy(max_retries=1)))
    result = orchestrator.execute_all()
    assert result["download"].status == "FAILED"
    assert calls["n"] == 2


def test_recovery_inspection_classifies_records():
    manager = RecoveryManager("run-1")
    report = manager.inspect([
        {"name": "a", "status": "RUNNING"},
        {"name": "b", "status": "FAILED"},
        {"name": "c", "status": "SUCCESS"},
        {"name": "d", "status": "SKIPPED"},
    ], checkpoint_fingerprints={"a": "fp-a"},
       expected_fingerprints={"a": "fp-a"})
    actions = {item.stage_name: item.action for item in report.decisions}
    assert actions == {
        "a": RecoveryAction.REUSE_CHECKPOINT,
        "b": RecoveryAction.REEXECUTE,
        "c": RecoveryAction.MANUAL_REVIEW,
        "d": RecoveryAction.BLOCK_DEPENDENTS,
    }


def test_recovery_reconciles_stale_running_without_mutating_input():
    manager = RecoveryManager("run-2")
    original = [{"name": "a", "status": "RUNNING", "status_history": []}]
    result = manager.reconcile(original)
    assert result[0]["status"] == "INTERRUPTED"
    assert result[0]["status_history"][-1]["reason"] == "restart_reconciliation"
    assert original[0]["status"] == "RUNNING"


def test_recovery_report_atomic_persistence(tmp_path):
    manager = RecoveryManager("run-3", journal_directory=tmp_path)
    report = manager.inspect([{"name": "a", "status": "RUNNING"}])
    path = manager.save_report(report)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["run_id"] == "run-3"
    assert payload["decisions"][0]["action"] == "MARK_INTERRUPTED"


def test_orchestrator_recovery_helpers():
    orchestrator = StageOrchestrator(run_id="run-4")
    records = [{"name": "stage", "status": "RUNNING"}]
    report = orchestrator.inspect_recovery(records)
    assert report.decisions[0].action == RecoveryAction.MARK_INTERRUPTED
    reconciled = orchestrator.reconcile_interrupted(records)
    assert reconciled[0]["status"] == "INTERRUPTED"


def test_checkpoint_failure_does_not_retry_business_action(tmp_path):
    from execution.checkpoints import CheckpointStore

    calls = {"n":  0}
    def action(ctx):
        calls["n"] += 1
        return {"written": True}

    store = CheckpointStore("checkpoint-failure", tmp_path)
    def fail_save(*args, **kwargs):
        raise OSError("disk unavailable")
    store.save = fail_save

    orchestrator = StageOrchestrator(run_id="checkpoint-failure")
    orchestrator.register(StageSpec(
        "write", action,
        retry_policy=RetryPolicy(max_retries=3),
    ))
    outcomes = orchestrator.execute_all(
        StageContext(run_id="checkpoint-failure"),
        checkpoint_store=store,
    )
    assert calls["n"] == 1
    assert outcomes["write"].status == "WARNING"
    assert outcomes["write"].result == {"written": True}
    assert "OSError: disk unavailable" in outcomes["write"].error
    assert orchestrator.records[0]["status"] == "WARNING"


def test_checkpoint_name_without_matching_fingerprint_is_not_reused():
    manager = RecoveryManager("fingerprint-run")
    report = manager.inspect(
        [{"name": "stage", "status": "RUNNING"}],
        checkpoint_fingerprints={"stage": "old-fingerprint"},
        expected_fingerprints={"stage": "new-fingerprint"},
    )
    decision = report.decisions[0]
    assert decision.action == RecoveryAction.REEXECUTE
    assert not decision.checkpoint_available


def test_checkpoint_is_reused_only_for_exact_fingerprint():
    manager = RecoveryManager("fingerprint-run")
    report = manager.inspect(
        [{"name": "stage", "status": "FAILED"}],
        checkpoint_fingerprints={"stage": "same"},
        expected_fingerprints={"stage": "same"},
    )
    assert report.decisions[0].action == RecoveryAction.REUSE_CHECKPOINT


def test_reconcile_run_persists_interrupted_stage_and_report(tmp_path):
    import run_registry
    from execution.checkpoints import CheckpointStore

    run_dir = tmp_path / "runs"
    record = run_registry.create_run({"test": True}, run_dir=run_dir)
    run_registry.update_run(
        record["run_id"],
        {"stages": [{"name": "collector", "status": "RUNNING", "status_history": []}]},
        run_dir=run_dir,
    )
    manager = RecoveryManager(
        record["run_id"], journal_directory=tmp_path / "recovery"
    )
    store = CheckpointStore(record["run_id"], tmp_path / "checkpoints")
    updated, report = manager.reconcile_run(
        run_registry,
        run_dir=run_dir,
        execution_lock_path=tmp_path / "leases" / f"{record['run_id']}.lock",
        checkpoint_store=store,
    )
    assert updated["stages"][0]["status"] == "INTERRUPTED"
    assert updated["status"] == "INTERRUPTED"
    assert updated["status_category"] == "INTERRUPTED"
    assert updated["finished_at"] is not None
    assert report.decisions[0].action == RecoveryAction.MARK_INTERRUPTED
    assert (tmp_path / "recovery" / f"{record['run_id']}.recovery.json").exists()


def test_reconcile_run_refuses_when_execution_lease_is_held(tmp_path):
    import run_registry
    from execution.locks import FileLock

    run_dir = tmp_path / "runs"
    record = run_registry.create_run({"test": True}, run_dir=run_dir)
    lease_path = tmp_path / "leases" / f"{record['run_id']}.lock"
    manager = RecoveryManager(record["run_id"])
    with FileLock(lease_path, timeout=0):
        with pytest.raises(Exception):
            manager.reconcile_run(
                run_registry, run_dir=run_dir,
                execution_lock_path=lease_path,
            )
