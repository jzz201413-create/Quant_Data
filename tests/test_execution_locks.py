from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from execution.locks import FileLock, LockTimeoutError, ResourceLockManager


def test_file_lock_excludes_second_thread(tmp_path: Path):
    path = tmp_path / "locks" / "resource.lock"
    entered = threading.Event()
    release = threading.Event()
    def holder():
        with FileLock(path, timeout=1):
            entered.set()
            release.wait(2)
    thread = threading.Thread(target=holder)
    thread.start()
    assert entered.wait(1)
    with pytest.raises(LockTimeoutError):
        with FileLock(path, timeout=0.05, poll_interval=0.01):
            pass
    release.set()
    thread.join(2)
    assert not thread.is_alive()


def test_lock_released_after_exception(tmp_path: Path):
    path = tmp_path / "resource.lock"
    with pytest.raises(RuntimeError):
        with FileLock(path):
            raise RuntimeError("boom")
    with FileLock(path, timeout=0.1):
        pass


def test_different_resources_can_be_locked_independently(tmp_path: Path):
    manager = ResourceLockManager(tmp_path / "locks", timeout=0.1)
    with manager.lock("resource-A"):
        with manager.lock("resource-B"):
            assert manager.lock_path("resource-A") != manager.lock_path("resource-B")


def test_acquire_many_deduplicates_and_sorts_resources(tmp_path: Path):
    manager = ResourceLockManager(tmp_path / "locks", timeout=0.1)
    with manager.acquire_many(["z", "a", "z"]):
        assert manager.lock_path("a").exists()
        assert manager.lock_path("z").exists()


def test_lock_timeout_validation(tmp_path: Path):
    with pytest.raises(ValueError):
        FileLock(tmp_path / "x", timeout=-1)


def _process_lock_holder(lock_path: str, ready, release):
    with FileLock(lock_path, timeout=3):
        ready.set()
        release.wait(3)


def test_file_lock_excludes_another_process(tmp_path: Path):
    import multiprocessing

    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    release = context.Event()
    path = str(tmp_path / "cross_process.lock")
    process = context.Process(target=_process_lock_holder, args=(path, ready, release))
    process.start()
    try:
        assert ready.wait(5)
        with pytest.raises(LockTimeoutError):
            with FileLock(path, timeout=0.1, poll_interval=0.01):
                pass
    finally:
        release.set()
        process.join(5)
        if process.is_alive():
            process.terminate()
            process.join()
    assert process.exitcode == 0
