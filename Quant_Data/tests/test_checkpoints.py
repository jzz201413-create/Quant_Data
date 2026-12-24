import json

import pytest

from execution.checkpoints import (
    CheckpointCorruptError, CheckpointSerializationError, CheckpointStore,
    canonical_fingerprint,
)
from execution.orchestrator import StageContext, StageOrchestrator, StageSpec


def test_checkpoint_save_and_get_matching_fingerprint(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    saved = store.save("universe", "fp-1", {"symbols": ["000001"]})
    loaded = store.get("universe", "fp-1")
    assert loaded == saved
    assert loaded.result == {"symbols": ["000001"]}


def test_checkpoint_is_not_reused_when_fingerprint_changes(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    store.save("collector", "old", {"rows": 10})
    assert store.get("collector", "new") is None


def test_only_success_or_warning_can_be_saved(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    with pytest.raises(ValueError):
        store.save("bad", "fp", None, status="FAILED")


def test_checkpoint_rejects_non_json_result(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    with pytest.raises(CheckpointSerializationError):
        store.save("bad", "fp", object())


def test_corrupt_checkpoint_is_reported(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text("{broken", encoding="utf-8")
    with pytest.raises(CheckpointCorruptError):
        store.get("stage", "fp")


def test_invalidate_and_invalidate_all(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    store.save("a", "1", 1)
    store.save("b", "2", 2)
    assert store.invalidate("a") is True
    assert store.invalidate("missing") is False
    assert store.invalidate_all() == 1
    assert store.list() == []


def test_canonical_fingerprint_is_order_independent_for_dicts():
    assert canonical_fingerprint({"a": 1, "b": 2}) == canonical_fingerprint({"b": 2, "a": 1})


def test_orchestrator_reuses_checkpoint_without_rerunning_action(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    calls = {"count": 0}

    def action(context):
        calls["count"] += 1
        return {"value": 42}

    first = StageOrchestrator(run_id="run_001")
    first.register(StageSpec("calculate", action, metadata={"version": 1}))
    first_result = first.execute_all(checkpoint_store=store)
    assert first_result["calculate"].cached is False
    assert calls["count"] == 1

    second = StageOrchestrator(run_id="run_001")
    second.register(StageSpec("calculate", action, metadata={"version": 1}))
    second_result = second.execute_all(checkpoint_store=store)
    assert second_result["calculate"].cached is True
    assert second_result["calculate"].result == {"value": 42}
    assert calls["count"] == 1
    assert second.get_records()[0]["metadata"]["cache_hit"] is True


def test_changed_metadata_invalidates_stage_checkpoint(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    calls = {"count": 0}

    def action(context):
        calls["count"] += 1
        return calls["count"]

    first = StageOrchestrator(run_id="run_001")
    first.register(StageSpec("stage", action, metadata={"source_version": 1}))
    first.execute_all(checkpoint_store=store)

    second = StageOrchestrator(run_id="run_001")
    second.register(StageSpec("stage", action, metadata={"source_version": 2}))
    result = second.execute_all(checkpoint_store=store)
    assert result["stage"].cached is False
    assert calls["count"] == 2


def test_dependency_result_participates_in_downstream_fingerprint(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    calls = {"downstream": 0}

    def source_action(context):
        return context.metadata["source_value"]

    def downstream_action(context):
        calls["downstream"] += 1
        return context.state["source"] * 10

    def build(source_value):
        orchestrator = StageOrchestrator(run_id="run_001")
        context = StageContext(run_id="run_001", metadata={"source_value": source_value})
        orchestrator.register(StageSpec("source", source_action,
                                         fingerprint=lambda ctx: canonical_fingerprint(ctx.metadata["source_value"])))
        orchestrator.register(StageSpec("downstream", downstream_action, depends_on=("source",)))
        return orchestrator.execute_all(context, checkpoint_store=store)

    first = build(2)
    second = build(2)
    third = build(3)
    assert first["downstream"].cached is False
    assert second["downstream"].cached is True
    assert third["downstream"].cached is False
    assert calls["downstream"] == 2


def test_resume_false_forces_execution(tmp_path):
    store = CheckpointStore("run_001", tmp_path)
    store.save("stage", canonical_fingerprint({"stage": "stage", "metadata": {}, "dependencies": {}}), 1)
    calls = {"count": 0}

    def action(context):
        calls["count"] += 1
        return calls["count"]

    orchestrator = StageOrchestrator(run_id="run_001")
    orchestrator.register(StageSpec("stage", action))
    result = orchestrator.execute_all(checkpoint_store=store, resume=False)
    assert result["stage"].cached is False
    assert calls["count"] == 1
