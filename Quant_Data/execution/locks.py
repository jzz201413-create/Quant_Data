"""Cross-process file locks and resource isolation primitives (D09.5).

Locks are advisory and intended for local filesystems. Lock files are persistent:
removing a lock file while another process may have it open can split the lock domain.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator


class LockError(RuntimeError):
    """Base lock error."""


class LockTimeoutError(LockError):
    """Raised when a resource cannot be locked before the deadline."""


class LockAcquisitionError(LockError):
    """Raised when the operating-system lock operation fails."""


_LOCAL_GUARD = threading.Lock()
_LOCAL_LOCKS: dict[str, threading.Lock] = {}


def _local_lock(path: Path) -> threading.Lock:
    key = str(path.resolve()).casefold()
    with _LOCAL_GUARD:
        return _LOCAL_LOCKS.setdefault(key, threading.Lock())


class FileLock:
    """Exclusive cross-process and cross-thread lock backed by OS file locking."""

    def __init__(self, path: str | Path, *, timeout: float = 30.0,
                 poll_interval: float = 0.05):
        if timeout < 0 or poll_interval <= 0:
            raise ValueError("timeout 必须 >= 0，poll_interval 必须 > 0。")
        self.path = Path(path).expanduser().resolve()
        self.timeout = float(timeout)
        self.poll_interval = float(poll_interval)
        self._stream = None
        self._thread_lock: threading.Lock | None = None
        self._acquired = False

    def acquire(self) -> "FileLock":
        if self._acquired:
            raise LockAcquisitionError("同一个 FileLock 实例不能重复 acquire。")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.timeout
        local = _local_lock(self.path)
        remaining = max(0.0, deadline - time.monotonic())
        if not local.acquire(timeout=remaining):
            raise LockTimeoutError(f"等待线程锁超时：{self.path}")
        self._thread_lock = local
        try:
            self._stream = self.path.open("a+b")
            self._stream.seek(0, os.SEEK_END)
            if self._stream.tell() == 0:
                self._stream.write(b"\0")
                self._stream.flush()
            while True:
                try:
                    self._try_os_lock()
                    self._acquired = True
                    self._write_owner()
                    return self
                except (BlockingIOError, OSError) as exc:
                    if isinstance(exc, OSError) and getattr(exc, "winerror", None) not in (None, 33, 36):
                        # POSIX flock uses EACCES/EAGAIN; Windows uses sharing/lock violations.
                        if getattr(exc, "errno", None) not in (11, 13, 35):
                            raise LockAcquisitionError(f"操作系统锁失败：{exc}") from exc
                    if time.monotonic() >= deadline:
                        raise LockTimeoutError(f"等待资源锁超时：{self.path}") from exc
                    time.sleep(min(self.poll_interval, max(0.0, deadline - time.monotonic())))
        except Exception:
            self._close_stream()
            if self._thread_lock is not None:
                self._thread_lock.release()
                self._thread_lock = None
            raise

    def _try_os_lock(self) -> None:
        self._stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(self._stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(self._stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock_os(self) -> None:
        self._stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(self._stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(self._stream.fileno(), fcntl.LOCK_UN)

    def _write_owner(self) -> None:
        payload = json.dumps({
            "pid": os.getpid(), "thread_id": threading.get_ident(),
            "acquired_at": datetime.now(timezone.utc).isoformat(),
            "token": uuid.uuid4().hex,
        }, ensure_ascii=False).encode("utf-8")
        self._stream.seek(1)
        self._stream.truncate(1)
        self._stream.write(payload)
        self._stream.flush()
        os.fsync(self._stream.fileno())

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            self._stream.seek(1)
            self._stream.truncate(1)
            self._stream.flush()
            self._unlock_os()
        finally:
            self._acquired = False
            self._close_stream()
            if self._thread_lock is not None:
                self._thread_lock.release()
                self._thread_lock = None

    def _close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.close()
            finally:
                self._stream = None

    def __enter__(self) -> "FileLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


class ResourceLockManager:
    """Maps arbitrary resource names to stable lock files."""

    def __init__(self, directory: str | Path, *, timeout: float = 30.0,
                 poll_interval: float = 0.05):
        self.directory = Path(directory).expanduser().resolve()
        self.timeout = timeout
        self.poll_interval = poll_interval

    def lock_path(self, resource: str) -> Path:
        if not isinstance(resource, str) or not resource.strip():
            raise ValueError("resource 必须是非空字符串。")
        digest = hashlib.sha256(resource.encode("utf-8")).hexdigest()
        return self.directory / f"{digest}.lock"

    def lock(self, resource: str, *, timeout: float | None = None) -> FileLock:
        return FileLock(self.lock_path(resource),
                        timeout=self.timeout if timeout is None else timeout,
                        poll_interval=self.poll_interval)

    @contextmanager
    def acquire_many(self, resources: Iterable[str], *, timeout: float | None = None) -> Iterator[None]:
        """Acquire resources in deterministic order to prevent lock-order deadlocks."""
        names = sorted(set(resources))
        acquired: list[FileLock] = []
        try:
            for name in names:
                lock = self.lock(name, timeout=timeout)
                lock.acquire()
                acquired.append(lock)
            yield
        finally:
            for lock in reversed(acquired):
                lock.release()


@contextmanager
def resource_lock(directory: str | Path, resource: str, *, timeout: float = 30.0):
    """Convenience context manager for one named resource."""
    manager = ResourceLockManager(directory, timeout=timeout)
    with manager.lock(resource):
        yield
