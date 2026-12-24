"""Filesystem-backed Artifact Registry (D08.2).

Persists immutable Artifact, ArtifactVersion, RunAssociation and LineageRecord
metadata. Data files themselves are never copied or modified by this registry.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from execution.locks import FileLock

from artifact_models import (
    Artifact,
    ArtifactVersion,
    LineageRecord,
    RunAssociation,
)


class ArtifactRegistryError(RuntimeError):
    """Base exception for registry failures."""


class ArtifactNotFoundError(ArtifactRegistryError):
    """Requested Artifact does not exist."""


class ArtifactAlreadyExistsError(ArtifactRegistryError):
    """An immutable Artifact ID already exists with different content."""


class ArtifactRecordCorruptError(ArtifactRegistryError):
    """A persisted JSON record is invalid or inconsistent."""


class VersionNotFoundError(ArtifactRegistryError):
    """Requested Artifact Version does not exist."""


class VersionAlreadyExistsError(ArtifactRegistryError):
    """An immutable Version ID already exists with different content."""


class RunAssociationError(ArtifactRegistryError):
    """Run-to-Version association validation or persistence failed."""


class LineageValidationError(ArtifactRegistryError):
    """Lineage references, graph structure or persistence are invalid."""


class ArtifactRegistry:
    """Filesystem-backed registry for immutable data-artifact metadata."""

    def __init__(self, root_dir: str | Path):
        self.root_dir = Path(root_dir).expanduser().resolve()
        self.artifacts_dir = self.root_dir / "artifacts"
        self.versions_dir = self.root_dir / "versions"
        self.lineage_dir = self.root_dir / "lineage"
        self.runs_dir = self.root_dir / "runs"
        self._ensure_layout()

    def _ensure_layout(self) -> None:
        for directory in (
            self.artifacts_dir,
            self.versions_dir,
            self.lineage_dir,
            self.runs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _validate_id(value: str, field_name: str) -> str:
        if (
            not isinstance(value, str)
            or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)
        ):
            raise ValueError(f"{field_name} 必须是 64 位小写十六进制 SHA-256。")
        return value

    @staticmethod
    def _atomic_create_json(path: Path, payload: dict[str, Any]) -> None:
        """Atomically create a new immutable JSON record; never overwrite."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temp_name = stream.name
                json.dump(
                    payload,
                    stream,
                    ensure_ascii=False,
                    sort_keys=True,
                    indent=2,
                    allow_nan=False,
                )
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            # Hard-link creation is atomic and fails if destination exists.
            os.link(temp_name, path)
        except FileExistsError:
            raise
        except (OSError, TypeError, ValueError) as exc:
            raise ArtifactRegistryError(f"创建 Registry 记录失败：{path}") from exc
        finally:
            if temp_name:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        try:
            with path.open("r", encoding="utf-8") as stream:
                payload = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise ArtifactRecordCorruptError(f"无法读取 Registry JSON：{path}") from exc
        if not isinstance(payload, dict):
            raise ArtifactRecordCorruptError(f"Registry JSON 顶层必须是对象：{path}")
        return payload

    def _register_immutable(
        self,
        *,
        path: Path,
        payload: dict[str, Any],
        record_id: str,
        record_type: str,
    ) -> None:
        if path.exists():
            existing = self._read_json(path)
            if existing != payload:
                error = (
                    ArtifactAlreadyExistsError
                    if record_type == "Artifact"
                    else VersionAlreadyExistsError
                    if record_type == "Version"
                    else LineageValidationError
                )
                raise error(
                    f"{record_type} ID 已存在且内容不同，拒绝覆盖：{record_id}"
                )
            return

        try:
            self._atomic_create_json(path, payload)
        except FileExistsError:
            existing = self._read_json(path)
            if existing != payload:
                error = (
                    ArtifactAlreadyExistsError
                    if record_type == "Artifact"
                    else VersionAlreadyExistsError
                    if record_type == "Version"
                    else LineageValidationError
                )
                raise error(
                    f"{record_type} ID 已存在且内容不同，拒绝覆盖：{record_id}"
                )

    # ------------------------------------------------------------------
    # Artifact
    # ------------------------------------------------------------------

    def register_artifact(self, artifact: Artifact) -> Artifact:
        if not isinstance(artifact, Artifact):
            raise TypeError("artifact 必须是 artifact_models.Artifact。")
        path = self.artifacts_dir / f"{artifact.artifact_id}.json"
        self._register_immutable(
            path=path,
            payload=artifact.to_dict(),
            record_id=artifact.artifact_id,
            record_type="Artifact",
        )
        return self.get_artifact(artifact.artifact_id)

    def get_artifact(self, artifact_id: str) -> Artifact:
        artifact_id = self._validate_id(artifact_id, "artifact_id")
        path = self.artifacts_dir / f"{artifact_id}.json"
        if not path.exists():
            raise ArtifactNotFoundError(f"Artifact 不存在：{artifact_id}")
        payload = self._read_json(path)
        try:
            artifact = Artifact.from_dict(payload)
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactRecordCorruptError(
                f"Artifact 记录与数据模型不兼容：{path}"
            ) from exc
        if artifact.artifact_id != artifact_id:
            raise ArtifactRecordCorruptError(
                f"Artifact 文件名与记录内部 ID 不一致：{path}"
            )
        return artifact

    # ------------------------------------------------------------------
    # Artifact Version
    # ------------------------------------------------------------------

    def register_version(self, version: ArtifactVersion) -> ArtifactVersion:
        if not isinstance(version, ArtifactVersion):
            raise TypeError("version 必须是 artifact_models.ArtifactVersion。")
        self.get_artifact(version.artifact_id)
        path = self.versions_dir / f"{version.version_id}.json"
        self._register_immutable(
            path=path,
            payload=version.to_dict(),
            record_id=version.version_id,
            record_type="Version",
        )
        return self.get_version(version.version_id)

    def get_version(self, version_id: str) -> ArtifactVersion:
        version_id = self._validate_id(version_id, "version_id")
        path = self.versions_dir / f"{version_id}.json"
        if not path.exists():
            raise VersionNotFoundError(f"Version 不存在：{version_id}")
        payload = self._read_json(path)
        try:
            version = ArtifactVersion.from_dict(payload)
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactRecordCorruptError(
                f"Version 记录与数据模型不兼容：{path}"
            ) from exc
        if version.version_id != version_id:
            raise ArtifactRecordCorruptError(
                f"Version 文件名与记录内部 ID 不一致：{path}"
            )
        if not (self.artifacts_dir / f"{version.artifact_id}.json").is_file():
            raise ArtifactRecordCorruptError(
                f"Version 引用了不存在的 Artifact：{version.artifact_id}"
            )
        return version

    def list_versions(self, artifact_id: str) -> list[ArtifactVersion]:
        artifact_id = self._validate_id(artifact_id, "artifact_id")
        self.get_artifact(artifact_id)
        versions = []
        for path in sorted(self.versions_dir.glob("*.json")):
            version = self.get_version(path.stem)
            if version.artifact_id == artifact_id:
                versions.append(version)
        return versions

    # ------------------------------------------------------------------
    # Run Association
    # ------------------------------------------------------------------

    @staticmethod
    def _run_directory_key(run_id: str) -> str:
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id 必须是非空字符串。")
        return hashlib.sha256(run_id.encode("utf-8")).hexdigest()

    def register_run_association(
        self, association: RunAssociation
    ) -> RunAssociation:
        if not isinstance(association, RunAssociation):
            raise TypeError("association 必须是 artifact_models.RunAssociation。")
        version = self.get_version(association.version_id)
        if version.artifact_id != association.artifact_id:
            raise RunAssociationError(
                "RunAssociation 的 artifact_id 与 Version 所属 Artifact 不一致。"
            )

        run_key = self._run_directory_key(association.run_id)
        path = self.runs_dir / run_key / f"{association.version_id}.json"
        payload = association.to_dict()

        if path.exists():
            existing = self._read_json(path)
            if existing != payload:
                raise RunAssociationError(
                    "该 Run 与 Version 已有关联，但关联内容不同；拒绝覆盖。"
                )
            return self._restore_association(existing, path)

        try:
            self._atomic_create_json(path, payload)
        except FileExistsError:
            existing = self._read_json(path)
            if existing != payload:
                raise RunAssociationError(
                    "并发登记产生冲突的 RunAssociation；拒绝覆盖。"
                )
            return self._restore_association(existing, path)
        return association

    @staticmethod
    def _restore_association(
        payload: dict[str, Any], path: Path
    ) -> RunAssociation:
        try:
            return RunAssociation.from_dict(payload)
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactRecordCorruptError(
                f"RunAssociation 记录与数据模型不兼容：{path}"
            ) from exc

    def list_run_associations(self, run_id: str) -> list[RunAssociation]:
        run_key = self._run_directory_key(run_id)
        directory = self.runs_dir / run_key
        if not directory.exists():
            return []

        associations = []
        for path in sorted(directory.glob("*.json")):
            payload = self._read_json(path)
            association = self._restore_association(payload, path)
            if association.run_id != run_id:
                raise ArtifactRecordCorruptError(
                    f"RunAssociation 文件夹与记录内部 run_id 不一致：{path}"
                )
            if path.stem != association.version_id:
                raise ArtifactRecordCorruptError(
                    f"RunAssociation 文件名与 version_id 不一致：{path}"
                )
            version = self.get_version(association.version_id)
            if version.artifact_id != association.artifact_id:
                raise ArtifactRecordCorruptError(
                    f"RunAssociation 引用的 Artifact 与 Version 不一致：{path}"
                )
            associations.append(association)
        return associations

    # ------------------------------------------------------------------
    # Lineage
    # ------------------------------------------------------------------

    def _load_all_lineage(self) -> list[LineageRecord]:
        records: list[LineageRecord] = []
        for path in sorted(self.lineage_dir.glob("*.json")):
            payload = self._read_json(path)
            try:
                record = LineageRecord.from_dict(payload)
            except (KeyError, TypeError, ValueError) as exc:
                raise ArtifactRecordCorruptError(
                    f"Lineage 记录与数据模型不兼容：{path}"
                ) from exc
            if record.lineage_id != path.stem:
                raise ArtifactRecordCorruptError(
                    f"Lineage 文件名与记录内部 ID 不一致：{path}"
                )
            records.append(record)
        return records

    def _would_create_cycle(
        self, parent_version_id: str, child_version_id: str
    ) -> bool:
        """Return True if adding parent -> child would close a directed cycle."""
        adjacency: dict[str, set[str]] = {}
        for record in self._load_all_lineage():
            adjacency.setdefault(record.parent_version_id, set()).add(
                record.child_version_id
            )

        # A cycle is created exactly when child can already reach parent.
        stack = [child_version_id]
        visited: set[str] = set()
        while stack:
            current = stack.pop()
            if current == parent_version_id:
                return True
            if current in visited:
                continue
            visited.add(current)
            stack.extend(adjacency.get(current, ()))
        return False

    def register_lineage(self, lineage: LineageRecord) -> LineageRecord:
        """Register an edge while serializing graph check + durable creation."""
        lock_path = self.root_dir / ".locks" / "lineage-graph.lock"
        with FileLock(lock_path, timeout=120.0):
            return self._register_lineage_locked(lineage)

    def _register_lineage_locked(self, lineage: LineageRecord) -> LineageRecord:
        if not isinstance(lineage, LineageRecord):
            raise TypeError("lineage 必须是 artifact_models.LineageRecord。")

        # Both endpoints must refer to registered, valid versions.
        self.get_version(lineage.parent_version_id)
        self.get_version(lineage.child_version_id)

        path = self.lineage_dir / f"{lineage.lineage_id}.json"
        payload = lineage.to_dict()

        # Exact duplicate registration is idempotent. Check it before graph
        # validation because the edge already exists in the persisted graph.
        if path.exists():
            existing = self._read_json(path)
            if existing != payload:
                raise LineageValidationError(
                    f"Lineage ID 已存在且内容不同，拒绝覆盖：{lineage.lineage_id}"
                )
            return self._restore_lineage(existing, path)

        if self._would_create_cycle(
            lineage.parent_version_id, lineage.child_version_id
        ):
            raise LineageValidationError(
                "该 Lineage 会形成有向环，拒绝登记。"
            )

        try:
            self._atomic_create_json(path, payload)
        except FileExistsError:
            existing = self._read_json(path)
            if existing != payload:
                raise LineageValidationError(
                    f"Lineage ID 已存在且内容不同，拒绝覆盖：{lineage.lineage_id}"
                )
            return self._restore_lineage(existing, path)

        return lineage

    @staticmethod
    def _restore_lineage(
        payload: dict[str, Any], path: Path
    ) -> LineageRecord:
        try:
            return LineageRecord.from_dict(payload)
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactRecordCorruptError(
                f"Lineage 记录与数据模型不兼容：{path}"
            ) from exc

    def list_lineage(self, version_id: str) -> list[LineageRecord]:
        """List all incoming and outgoing lineage edges touching a version."""
        version_id = self._validate_id(version_id, "version_id")
        self.get_version(version_id)

        records = self._load_all_lineage()
        result = []
        for record in records:
            if version_id not in (
                record.parent_version_id,
                record.child_version_id,
            ):
                continue
            # Validate endpoints when reading as well as when registering.
            self.get_version(record.parent_version_id)
            self.get_version(record.child_version_id)
            result.append(record)

        # Files are named by SHA-256 lineage IDs, whose lexical order does
        # not represent registration/creation order. Return chronological
        # order instead; lineage_id provides a deterministic tie-breaker.
        result.sort(
            key=lambda item: (
                datetime.fromisoformat(item.created_at),
                item.transformation,
                item.lineage_id,
            )
        )
        return result


__all__ = [
    "ArtifactRegistry",
    "ArtifactRegistryError",
    "ArtifactNotFoundError",
    "ArtifactAlreadyExistsError",
    "ArtifactRecordCorruptError",
    "VersionNotFoundError",
    "VersionAlreadyExistsError",
    "RunAssociationError",
    "LineageValidationError",
]
