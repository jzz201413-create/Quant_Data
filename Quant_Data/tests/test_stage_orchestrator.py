import pytest
from execution.orchestrator import (StageOrchestrator, StageSpec, StageContext,
    StageAlreadyActiveError, StageDependencyError)


def test_imperative_stage_lifecycle_and_history():
    orch = StageOrchestrator()
    token = orch.start_stage("collect")
    elapsed = orch.finish_stage(token, "SUCCESS", detail="3 files")
    record = orch.records[0]
    assert elapsed >= 0
    assert record["status"] == "SUCCESS"
    assert [x["to_status"] for x in record["status_history"]] == ["RUNNING", "SUCCESS"]


def test_cannot_start_second_stage_while_one_active():
    orch = StageOrchestrator()
    orch.start_stage("first")
    with pytest.raises(StageAlreadyActiveError):
        orch.start_stage("second")


def test_stage_cannot_be_completed_twice():
    orch = StageOrchestrator()
    token = orch.start_stage("first")
    orch.finish_stage(token)
    with pytest.raises(Exception):
        orch.finish_stage(token)


def test_context_manager_marks_failure_and_reraises():
    orch = StageOrchestrator()
    with pytest.raises(RuntimeError):
        with orch.stage("broken"):
            raise RuntimeError("boom")
    assert orch.records[0]["status"] == "FAILED"
    assert "boom" in orch.records[0]["error"]


def test_observer_failure_does_not_break_execution():
    orch = StageOrchestrator(on_change=lambda _: (_ for _ in ()).throw(RuntimeError("observer")))
    token = orch.start_stage("one")
    orch.finish_stage(token)
    assert orch.records[0]["status"] == "SUCCESS"
    assert len(orch.observer_errors) == 2


def test_dag_execution_respects_dependencies_and_passes_shared_context():
    orch = StageOrchestrator()
    orch.register(StageSpec("universe", lambda ctx: ["000001"]))
    orch.register(StageSpec("collect", lambda ctx: len(ctx.state["universe"]), ("universe",)))
    results = orch.execute_all(StageContext())
    assert results["collect"].result == 1
    assert [r["name"] for r in orch.records] == ["universe", "collect"]


def test_failed_dependency_skips_downstream_stage():
    orch = StageOrchestrator()
    orch.register(StageSpec("bad", lambda ctx: 1 / 0))
    orch.register(StageSpec("downstream", lambda ctx: pytest.fail("must not run"), ("bad",)))
    results = orch.execute_all()
    assert results["bad"].status == "FAILED"
    assert results["downstream"].status == "SKIPPED"


def test_unknown_dependency_rejected():
    orch = StageOrchestrator()
    orch.register(StageSpec("a", lambda ctx: None, ("missing",)))
    with pytest.raises(StageDependencyError):
        orch.validate_plan()


def test_cycle_rejected():
    orch = StageOrchestrator()
    orch.register(StageSpec("a", lambda ctx: None, ("b",)))
    orch.register(StageSpec("b", lambda ctx: None, ("a",)))
    with pytest.raises(StageDependencyError):
        orch.validate_plan()


def test_skip_is_a_terminal_record():
    orch = StageOrchestrator()
    record = orch.skip_stage("not_needed", reason="cache hit")
    assert record["status"] == "SKIPPED"
    assert record["duration_seconds"] == 0.0


def test_stop_on_failure_skips_even_independent_remaining_stages():
    orch = StageOrchestrator()
    orch.register(StageSpec("bad", lambda ctx: 1 / 0))
    orch.register(StageSpec("independent", lambda ctx: "should not run"))
    results = orch.execute_all(stop_on_failure=True)
    assert results["bad"].status == "FAILED"
    assert results["independent"].status == "SKIPPED"


def test_continue_mode_runs_independent_stage_after_failure():
    orch = StageOrchestrator()
    orch.register(StageSpec("bad", lambda ctx: 1 / 0))
    orch.register(StageSpec("independent", lambda ctx: "ran"))
    results = orch.execute_all(stop_on_failure=False)
    assert results["bad"].status == "FAILED"
    assert results["independent"].result == "ran"
