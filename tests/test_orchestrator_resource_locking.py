from concurrent.futures import ThreadPoolExecutor
import threading
import time

from execution.checkpoints import CheckpointStore
from execution.locks import ResourceLockManager
from execution.orchestrator import StageContext, StageOrchestrator, StageSpec


def test_two_orchestrators_same_run_execute_stage_once_with_checkpoint(tmp_path):
    manager = ResourceLockManager(tmp_path / "resource_locks", timeout=2)
    store_a = CheckpointStore("same_run", tmp_path / "checkpoints")
    store_b = CheckpointStore("same_run", tmp_path / "checkpoints")
    calls = []
    calls_lock = threading.Lock()

    def action(_context):
        with calls_lock:
            calls.append(1)
        time.sleep(0.08)
        return {"value": 42}

    def run(store):
        orchestrator = StageOrchestrator(run_id="same_run", lock_manager=manager)
        orchestrator.register(StageSpec("compute", action))
        return orchestrator.execute_all(StageContext(run_id="same_run"), checkpoint_store=store)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, [store_a, store_b]))
    assert len(calls) == 1
    assert results[0]["compute"].successful
    assert results[1]["compute"].successful
    assert sum(result["compute"].cached for result in results) == 1


def test_named_resource_serializes_different_runs(tmp_path):
    manager = ResourceLockManager(tmp_path / "resource_locks", timeout=2)
    guard = threading.Lock()
    active = 0
    maximum = 0

    def action(_context):
        nonlocal active, maximum
        with guard:
            active += 1
            maximum = max(maximum, active)
        time.sleep(0.06)
        with guard:
            active -= 1
        return True

    def run(run_id):
        orchestrator = StageOrchestrator(run_id=run_id, lock_manager=manager)
        orchestrator.register(StageSpec("write", action, resources=("shared:market-data",)))
        orchestrator.execute_all(StageContext(run_id=run_id))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, ["run_one", "run_two"]))
    assert maximum == 1
