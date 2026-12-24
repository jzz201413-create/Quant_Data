"""Application service for target-format conversion and output dataset management."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

import config
from .models import OutputDatasetRecord, OutputRequest
from .registry import DEFAULT_TARGET_REGISTRY, TargetRegistry
from .store import JsonOutputStore
from execution.locks import ResourceLockManager


class OutputManagementError(RuntimeError):
    pass


class OutputPathError(OutputManagementError):
    pass


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _directory_fingerprint(directory: Path, files: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(directory).as_posix().encode("utf-8")
        file_hash = bytes.fromhex(_file_sha256(path))
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(file_hash)
    return digest.hexdigest()


class OutputManager:
    """UI/API agnostic service for listing targets, converting and registering outputs."""

    def __init__(
        self,
        *,
        registry: TargetRegistry = DEFAULT_TARGET_REGISTRY,
        store_path: str | Path | None = None,
        output_root: str | Path | None = None,
    ):
        root = Path(config.PROJECT_ROOT).resolve()
        self.registry = registry
        self.output_root = Path(output_root or (root / "Exports")).expanduser().resolve()
        self.store = JsonOutputStore(store_path or (root / "Config" / "output_datasets.json"))
        self.lock_manager = ResourceLockManager(self.output_root / ".output_locks", timeout=180.0)

    def list_targets(self) -> list[dict[str, str]]:
        return self.registry.list_targets()

    def _resolve_destination(self, target_id: str, requested: str | None, fingerprint: str) -> Path:
        candidate = Path(requested).expanduser() if requested else Path(target_id) / fingerprint[:16]
        if not candidate.is_absolute():
            candidate = self.output_root / candidate
        candidate = candidate.resolve()
        try:
            candidate.relative_to(self.output_root)
        except ValueError as exc:
            raise OutputPathError(f"Output path must be inside configured output root: {self.output_root}") from exc
        if candidate == self.output_root:
            raise OutputPathError("Output path cannot be the output root itself.")
        return candidate

    @staticmethod
    def _output_fingerprint(destination: Path) -> tuple[str, int]:
        files = sorted(path for path in destination.rglob("*") if path.is_file())
        if not files:
            raise OutputManagementError("Target adapter produced an empty output directory.")
        digest = hashlib.sha256()
        for path in files:
            if path.is_symlink():
                raise OutputManagementError(f"Output datasets cannot contain symlinks: {path}")
            relative = path.relative_to(destination).as_posix().encode("utf-8")
            digest.update(len(relative).to_bytes(8, "big"))
            digest.update(relative)
            digest.update(bytes.fromhex(_file_sha256(path)))
        return digest.hexdigest(), len(files)

    @staticmethod
    def _write_manifest(destination: Path, manifest: dict[str, Any]) -> None:
        path = destination / ".quant_data_output.json"
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temp, path)

    def convert(self, request: OutputRequest | dict[str, Any]) -> dict[str, Any]:
        if isinstance(request, dict):
            request = OutputRequest(**request)
        if not isinstance(request, OutputRequest):
            raise TypeError("request must be OutputRequest or dict")
        adapter = self.registry.get(request.target_id)
        source_dir = Path(request.source_dir).expanduser().resolve()
        if not source_dir.is_dir():
            raise FileNotFoundError(source_dir)
        source_files = sorted(source_dir.glob("*.parquet"))
        if not source_files:
            raise OutputManagementError(f"No canonical Parquet source files found in {source_dir}")
        # Collector and output conversion share the project-wide execution lock
        # directory and the exact market-daily:<adjust>:<symbol> resource key.
        # Copy every input while holding its writer lock, then convert only the
        # immutable snapshot. This closes the fingerprint/read TOCTOU window.
        snapshot_root = Path(tempfile.mkdtemp(prefix="quant-data-source-snapshot-", dir=self.output_root.parent))
        snapshot_dir = snapshot_root / "source"
        snapshot_dir.mkdir()
        storage_locks = ResourceLockManager(Path(config.PROJECT_ROOT).resolve() / ".execution_locks", timeout=180.0)
        try:
            with ExitStack() as stack:
                for source_file in source_files:
                    symbol = source_file.stem.zfill(6)
                    stack.enter_context(storage_locks.lock(f"market-daily:{request.adjustment}:{symbol}"))
                snapshot_files = []
                for source_file in source_files:
                    target_file = snapshot_dir / source_file.name
                    shutil.copy2(source_file, target_file)
                    snapshot_files.append(target_file)
            source_fingerprint = _directory_fingerprint(snapshot_dir, snapshot_files)
        except Exception:
            shutil.rmtree(snapshot_root, ignore_errors=True)
            raise
        try:
            destination = self._resolve_destination(request.target_id, request.output_path, source_fingerprint)
            try:
                destination.relative_to(source_dir)
            except ValueError:
                pass
            else:
                raise OutputPathError("Output directory cannot be inside the source directory.")
            try:
                source_dir.relative_to(destination)
            except ValueError:
                pass
            else:
                raise OutputPathError("Output directory cannot contain the source directory.")

            # Serialize conversions targeting the same destination across threads and processes.
            resource = f"output-destination:{destination.as_posix().casefold()}"
            with self.lock_manager.lock(resource):
                return self._convert_locked(
                    request=request,
                    adapter=adapter,
                    source_dir=snapshot_dir,
                    source_path=source_dir,
                    source_fingerprint=source_fingerprint,
                    destination=destination,
                )
        finally:
            shutil.rmtree(snapshot_root, ignore_errors=True)

    def _convert_locked(
        self,
        *,
        request: OutputRequest,
        adapter,
        source_dir: Path,
        source_path: Path,
        source_fingerprint: str,
        destination: Path,
    ) -> dict[str, Any]:
        registered = next((
            item for item in self.store.read()["datasets"]
            if item.get("output_path") and Path(item["output_path"]).resolve() == destination.resolve()
        ), None)
        if registered is not None:
            same_request = (
                registered.get("target_id") == request.target_id
                and registered.get("adjustment") == request.adjustment
                and registered.get("source_fingerprint") == source_fingerprint
            )
            if same_request and not request.overwrite:
                existing_check = self.verify_dataset(registered["dataset_id"])
                if existing_check.get("valid"):
                    return registered
                raise OutputManagementError(
                    "The registered output dataset has been modified or damaged; it is immutable and must be regenerated at a new output_path."
                )
            raise OutputPathError(
                "Registered output datasets are immutable; choose a new output_path instead of overwriting a registered dataset."
            )

        if destination.exists():
            if not request.overwrite:
                raise OutputPathError(f"Output path already exists: {destination}. Set overwrite=True to replace an unregistered directory.")
            if destination.is_file() or destination.is_symlink():
                raise OutputPathError("Existing output path must be a directory, not a file or symlink.")

        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = destination.parent / f".{destination.name}.staging-{uuid4().hex}"
        backup = None
        promoted = False
        try:
            result = adapter.convert(
                source_dir,
                staging,
                adjustment=request.adjustment,
                options=dict(request.options),
            )
            if not staging.is_dir():
                raise OutputManagementError("Target adapter did not create its staging directory.")
            output_fingerprint, output_files = self._output_fingerprint(staging)
            manifest = {
                "schema_version": 1,
                "target_id": request.target_id,
                "adjustment": request.adjustment,
                "source_path": source_path.as_posix(),
                "source_fingerprint": source_fingerprint,
                "adapter_payload_fingerprint": output_fingerprint,
                "adapter_payload_file_count": output_files,
                "adapter_metadata": result.metadata,
            }
            self._write_manifest(staging, manifest)
            if destination.exists():
                backup = destination.parent / f".{destination.name}.backup-{uuid4().hex}"
                os.replace(destination, backup)
                try:
                    os.replace(staging, destination)
                    promoted = True
                except Exception:
                    os.replace(backup, destination)
                    backup = None
                    raise
            else:
                os.replace(staging, destination)
                promoted = True
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

        final_fingerprint, final_file_count = self._output_fingerprint(destination)
        record = OutputDatasetRecord(
            dataset_id=uuid4().hex,
            target_id=request.target_id,
            source_path=str(source_path),
            output_path=str(destination),
            adjustment=request.adjustment,
            source_fingerprint=source_fingerprint,
            output_fingerprint=final_fingerprint,
            file_count=final_file_count,
            row_count=result.rows,
            instrument_count=result.instruments,
            date_count=result.dates,
            adapter_metadata={**result.metadata, "adapter_status": result.status},
        )
        try:
            self.store.add(record.to_dict())
        except Exception:
            if promoted:
                shutil.rmtree(destination, ignore_errors=True)
            if backup is not None and backup.exists():
                os.replace(backup, destination)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        return record.to_dict()

    def list_datasets(self, *, target_id: str | None = None) -> list[dict[str, Any]]:
        records = self.store.read()["datasets"]
        if target_id is not None:
            target_id = str(target_id).strip().lower()
            records = [item for item in records if item.get("target_id") == target_id]
        return sorted(records, key=lambda item: item.get("created_at", ""), reverse=True)

    def get_dataset(self, dataset_id: str) -> dict[str, Any]:
        for record in self.store.read()["datasets"]:
            if record.get("dataset_id") == dataset_id:
                return record
        raise KeyError(f"Output dataset {dataset_id!r} was not found.")

    def verify_dataset(self, dataset_id: str) -> dict[str, Any]:
        record = self.get_dataset(dataset_id)
        path = Path(record["output_path"])
        if not path.is_dir():
            return {"dataset_id": dataset_id, "valid": False, "reason": "output directory missing"}
        fingerprint, file_count = self._output_fingerprint(path)
        valid = fingerprint == record["output_fingerprint"] and file_count == record["file_count"]
        return {"dataset_id": dataset_id, "valid": valid, "file_count": file_count, "fingerprint": fingerprint, "reason": None if valid else "output content differs from registered fingerprint"}
