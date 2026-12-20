"""Atomic, cross-process JSON persistence for source definitions."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from execution.locks import ResourceLockManager


class SourceStoreError(RuntimeError):
    pass


class JsonSourceStore:
    SCHEMA_VERSION = 1

    def __init__(self, path: str | Path, *, lock_timeout: float = 30.0):
        self.path = Path(path).expanduser().resolve()
        self.lock_manager = ResourceLockManager(self.path.parent / ".source_locks", timeout=lock_timeout)
        self.resource_name = f"data-source-store:{self.path.as_posix().casefold()}"

    def _read_unlocked(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema_version": self.SCHEMA_VERSION, "sources": []}
        try:
            with self.path.open("r", encoding="utf-8") as stream:
                payload = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise SourceStoreError(f"Cannot read source store {self.path}: {exc}") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != self.SCHEMA_VERSION:
            raise SourceStoreError("Unsupported or malformed source store schema.")
        if not isinstance(payload.get("sources"), list):
            raise SourceStoreError("Source store field 'sources' must be a list.")
        return payload

    def read(self) -> dict[str, Any]:
        with self.lock_manager.lock(self.resource_name):
            return self._read_unlocked()

    def write(self, payload: dict[str, Any]) -> None:
        if payload.get("schema_version") != self.SCHEMA_VERSION or not isinstance(payload.get("sources"), list):
            raise SourceStoreError("Refusing to write malformed source-store payload.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_manager.lock(self.resource_name):
            fd, temp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp_name, self.path)
                # Best-effort directory sync on POSIX; Windows does not support opening directories this way.
                if os.name != "nt":
                    dir_fd = os.open(self.path.parent, os.O_RDONLY)
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
            except Exception:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise

    def update(self, mutator):
        """Run read-modify-write under one lock to prevent lost updates."""
        with self.lock_manager.lock(self.resource_name):
            payload = self._read_unlocked()
            updated = mutator(payload)
            if updated is not None:
                payload = updated
            if payload.get("schema_version") != self.SCHEMA_VERSION or not isinstance(payload.get("sources"), list):
                raise SourceStoreError("Mutator produced malformed source-store payload.")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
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
