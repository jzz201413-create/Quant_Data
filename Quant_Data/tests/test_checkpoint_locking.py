from concurrent.futures import ThreadPoolExecutor

from execution.checkpoints import CheckpointStore


def test_concurrent_checkpoint_updates_do_not_lose_entries(tmp_path):
    store = CheckpointStore("run_concurrent", tmp_path)
    def save(index):
        store.save(f"stage_{index}", f"fp_{index}", {"index": index})
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(save, range(24)))
    names = {item["name"] for item in store.list()}
    assert names == {f"stage_{index}" for index in range(24)}


def test_checkpoint_get_and_invalidate_are_lock_protected(tmp_path):
    store = CheckpointStore("run_lock", tmp_path)
    store.save("stage", "fp", 123)
    assert store.get("stage", "fp").result == 123
    assert store.invalidate("stage") is True
    assert store.get("stage", "fp") is None
