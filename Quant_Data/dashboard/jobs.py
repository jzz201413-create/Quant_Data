"""Persistent local background-job coordinator for output conversions."""
from __future__ import annotations

import json
import os
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Callable
from uuid import uuid4

from execution.locks import ResourceLockManager


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ConversionJobManager:
    """Runs conversions off-request and persists job lifecycle snapshots.

    The output dataset registry remains the source of truth for completed data.
    Jobs that were queued/running when the process stopped are recovered as
    INTERRUPTED; they are never silently re-run.
    """

    def __init__(self, *, max_workers: int = 2, store_path: str | Path | None = None):
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="qd-output")
        self._lock = RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._futures: dict[str, Future] = {}
        self.store_path = Path(store_path) if store_path else Path("Config/dashboard_jobs.json")
        self.store_path = self.store_path.expanduser().resolve()
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self._file_locks = ResourceLockManager(self.store_path.parent / ".dashboard_job_locks", timeout=30.0)
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            payload = json.loads(self.store_path.read_text(encoding="utf-8"))
            records = payload.get("jobs", [])
            if not isinstance(records, list):
                raise ValueError("jobs must be a list")
            for record in records:
                if not isinstance(record, dict) or not record.get("job_id"):
                    continue
                item = dict(record)
                if item.get("status") in {"QUEUED", "RUNNING"}:
                    item["status"] = "INTERRUPTED"
                    item["finished_at"] = _now()
                    item["error"] = {"type": "ProcessInterrupted", "message": "Dashboard process stopped before this job completed. Check the output dataset registry before submitting again."}
                self._jobs[item["job_id"]] = item
            self._persist()
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Cannot load dashboard job store {self.store_path}: {exc}") from exc

    def _persist(self) -> None:
        payload = {"schema_version": 1, "jobs": list(self._jobs.values())}
        data = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
        temp = self.store_path.with_name(self.store_path.name + f".{uuid4().hex}.tmp")
        with self._file_locks.lock("dashboard-jobs-store"):
            try:
                temp.write_text(data, encoding="utf-8")
                os.replace(temp, self.store_path)
            finally:
                temp.unlink(missing_ok=True)

    def submit(self, operation: Callable[[], dict[str, Any]], *, summary: dict[str, Any], kind: str = "OUTPUT_CONVERSION") -> dict[str, Any]:
        job_id = uuid4().hex
        record = {
            "job_id": job_id,
            "kind": str(kind),
            "status": "QUEUED",
            "created_at": _now(),
            "started_at": None,
            "finished_at": None,
            "summary": dict(summary),
            "result": None,
            "error": None,
        }
        with self._lock:
            self._jobs[job_id] = record
            self._persist()
        future = self._executor.submit(self._run, job_id, operation)
        with self._lock:
            self._futures[job_id] = future
        return self.get(job_id)

    def _run(self, job_id: str, operation: Callable[[], dict[str, Any]]) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job["status"] = "RUNNING"
            job["started_at"] = _now()
            self._persist()
        try:
            result = operation()
        except Exception as exc:
            with self._lock:
                job = self._jobs[job_id]
                job["status"] = "FAILED"
                job["error"] = {"type": type(exc).__name__, "message": str(exc)}
                job["finished_at"] = _now()
                self._persist()
        else:
            with self._lock:
                job = self._jobs[job_id]
                job["status"] = "SUCCESS"
                job["result"] = result
                job["finished_at"] = _now()
                self._persist()

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(job_id)
            import copy
            return copy.deepcopy(self._jobs[job_id])

    def list(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            ids = sorted(self._jobs, key=lambda key: self._jobs[key]["created_at"], reverse=True)[:limit]
            return [self.get(job_id) for job_id in ids]

    def shutdown(self, *, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=False)
