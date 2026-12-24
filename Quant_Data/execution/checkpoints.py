"""Durable checkpoints and deterministic idempotency keys for D09.3.

A checkpoint is reusable only when the stage name and input fingerprint match
and the stored status is SUCCESS or WARNING. Writes use atomic replacement.
This module intentionally does not implement cross-process locking (D09.5).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .locks import FileLock


class CheckpointError(RuntimeError):
    """Base checkpoint exception."""


class CheckpointCorruptError(CheckpointError):
    """Checkpoint file is unreadable or structurally invalid."""


class CheckpointSerializationError(CheckpointError):
    """A checkpoint payload cannot be represented as strict JSON."""


class CheckpointNotFoundError(CheckpointError):
    """Requested checkpoint file does not exist."""


def canonical_fingerprint(payload: Any) -> str:
    """Return SHA-256 for deterministic JSON-compatible input data."""
    try:
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise CheckpointSerializationError(
            "指纹输入必须是可稳定 JSON 序列化的数据；请为该 Stage 提供显式 fingerprint 函数。"
        ) from exc
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class Checkpoint:
    run_id: str
    stage_name: str
    fingerprint: str
    status: str
    result: Any
    created_at: str
    metadata: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id, "stage_name": self.stage_name,
            "fingerprint": self.fingerprint, "status": self.status,
            "result": self.result, "created_at": self.created_at,
            "metadata": dict(self.metadata),
        }


def _checkpoint_locked(method):
    """Serialize every checkpoint read/modify/write operation per Run."""
    def wrapped(self, *args, **kwargs):
        lock_path = self.directory / ".locks" / f"{self.run_id}.checkpoint.lock"
        with FileLock(lock_path, timeout=30.0):
            return method(self, *args, **kwargs)
    wrapped.__name__ = method.__name__
    wrapped.__doc__ = method.__doc__
    return wrapped


class CheckpointStore:
    """One atomic JSON checkpoint document per Run."""
    VERSION = 1
    REUSABLE_STATUSES = {"SUCCESS", "WARNING"}

    def __init__(self, run_id: str, directory: str | Path):
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
            raise ValueError("run_id 必须仅包含字母、数字、下划线或连字符。")
        self.run_id = run_id
        self.directory = Path(directory).expanduser().resolve()
        self.path = self.directory / f"{run_id}.checkpoints.json"

    def _empty(self) -> dict[str, Any]:
        return {"schema_version": self.VERSION, "run_id": self.run_id, "checkpoints": {}}

    def _read(self, *, create: bool = False) -> dict[str, Any]:
        if not self.path.exists():
            if create:
                return self._empty()
            raise CheckpointNotFoundError(f"Checkpoint 文件不存在：{self.path}")
        try:
            with self.path.open("r", encoding="utf-8") as stream:
                data = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise CheckpointCorruptError(f"Checkpoint 文件无法读取：{self.path}") from exc
        if (not isinstance(data, dict) or data.get("schema_version") != self.VERSION
                or data.get("run_id") != self.run_id or not isinstance(data.get("checkpoints"), dict)):
            raise CheckpointCorruptError("Checkpoint 文件结构或版本不合法。")
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", suffix=".tmp",
                prefix=f".{self.run_id}_", dir=self.directory, delete=False,
            ) as stream:
                temp_path = Path(stream.name)
                json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.path)
            temp_path = None
        except (OSError, TypeError, ValueError) as exc:
            raise CheckpointSerializationError(f"Checkpoint 原子写入失败：{exc}") from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    @_checkpoint_locked
    def get(self, stage_name: str, fingerprint: str) -> Checkpoint | None:
        data = self._read(create=True)
        item = data["checkpoints"].get(stage_name)
        if not isinstance(item, dict):
            return None
        if item.get("fingerprint") != fingerprint or item.get("status") not in self.REUSABLE_STATUSES:
            return None
        try:
            return Checkpoint(
                run_id=self.run_id, stage_name=stage_name,
                fingerprint=item["fingerprint"], status=item["status"],
                result=item.get("result"), created_at=item["created_at"],
                metadata=item.get("metadata", {}),
            )
        except (KeyError, TypeError) as exc:
            raise CheckpointCorruptError(f"阶段 {stage_name!r} 的 Checkpoint 结构损坏。") from exc

    @_checkpoint_locked
    def save(
        self, stage_name: str, fingerprint: str, result: Any, *,
        status: str = "SUCCESS", metadata: Mapping[str, Any] | None = None,
    ) -> Checkpoint:
        if not isinstance(stage_name, str) or not stage_name.strip():
            raise ValueError("stage_name 必须是非空字符串。")
        if not isinstance(fingerprint, str) or not fingerprint:
            raise ValueError("fingerprint 必须是非空字符串。")
        normalized_status = str(status).upper()
        if normalized_status not in self.REUSABLE_STATUSES:
            raise ValueError("只有 SUCCESS 或 WARNING 阶段可以保存为可复用 Checkpoint。")
        item = {
            "fingerprint": fingerprint, "status": normalized_status,
            "result": result, "created_at": datetime.now(timezone.utc).isoformat(),
            "metadata": dict(metadata or {}),
        }
        data = self._read(create=True)
        data["checkpoints"][stage_name] = item
        self._write(data)
        return Checkpoint(self.run_id, stage_name, fingerprint, normalized_status,
                          result, item["created_at"], item["metadata"])

    @_checkpoint_locked
    def invalidate(self, stage_name: str) -> bool:
        data = self._read(create=True)
        existed = stage_name in data["checkpoints"]
        if existed:
            del data["checkpoints"][stage_name]
            self._write(data)
        return existed

    @_checkpoint_locked
    def invalidate_all(self) -> int:
        data = self._read(create=True)
        count = len(data["checkpoints"])
        if count:
            data["checkpoints"] = {}
            self._write(data)
        return count

    @_checkpoint_locked
    def list(self) -> list[dict[str, Any]]:
        data = self._read(create=True)
        return [dict(name=name, **item) for name, item in sorted(data["checkpoints"].items())]
