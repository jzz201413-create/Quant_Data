"""Atomic JSON persistence for output dataset registrations."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from execution.locks import ResourceLockManager


class OutputStoreError(RuntimeError):
    pass


class JsonOutputStore:
    SCHEMA_VERSION = 1

    def __init__(self, path: str | Path, *, lock_timeout: float = 60.0):
        self.path = Path(path).expanduser().resolve()
        self.lock_manager = ResourceLockManager(self.path.parent / ".output_locks", timeout=lock_timeout)
        self.resource_name = f"output-dataset-store:{self.path.as_posix().casefold()}"

    def _read_unlocked(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema_version": self.SCHEMA_VERSION, "datasets": []}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise OutputStoreError(f"Cannot read output registry {self.path}: {exc}") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != self.SCHEMA_VERSION or not isinstance(payload.get("datasets"), list):
            raise OutputStoreError("Malformed or unsupported output registry schema.")
        return payload

    def read(self) -> dict[str, Any]:
        with self.lock_manager.lock(self.resource_name):
            return self._read_unlocked()

    def add(self, record: dict[str, Any]) -> None:
        def mutate(payload):
            if any(item.get("dataset_id") == record.get("dataset_id") for item in payload["datasets"]):
                raise OutputStoreError(f"Dataset {record.get('dataset_id')!r} already exists.")
            payload["datasets"].append(record)
            return payload
        self.update(mutate)

    def update(self, mutator) -> dict[str, Any]:
        with self.lock_manager.lock(self.resource_name):
            payload = self._read_unlocked()
            changed = mutator(payload)
            if changed is not None:
                payload = changed
            if payload.get("schema_version") != self.SCHEMA_VERSION or not isinstance(payload.get("datasets"), list):
                raise OutputStoreError("Mutator produced malformed output registry data.")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp_name, self.path)
            except Exception:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise
            return payload
