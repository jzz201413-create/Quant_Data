"""Artifact Registrar: validate and register Pipeline-produced Parquet files (D08.3)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from artifact_models import (
    Artifact, ArtifactKey, ArtifactVersion, RunAssociation, LineageRecord,
    ArtifactType, calculate_file_sha256, generate_artifact_id, generate_version_id,
)
from artifact_registry import (
    ArtifactNotFoundError, ArtifactRegistry, VersionNotFoundError,
)
import run_registry


class ArtifactRegistrarError(RuntimeError):
    """Base error raised while registering a produced artifact."""


class RunNotActiveError(ArtifactRegistrarError):
    """The associated Pipeline run does not exist or is no longer RUNNING."""


class ParquetValidationError(ArtifactRegistrarError):
    """A produced Parquet file is unreadable or violates the stock-daily contract."""


class ArtifactVersionConflictError(ArtifactRegistrarError):
    """A stable version ID already exists with conflicting immutable metadata."""


class ArtifactRegistrar:
    """Register final stock-daily Parquet outputs and associate them with a Run.

    The registrar never modifies data files. The Registry root defaults to
    ``PROJECT_ROOT / Artifact_Registry`` and Run records use run_registry's
    configured default directory.
    """

    def __init__(self, registry: ArtifactRegistry | None = None, *, registry_root=None,
                 run_registry_module=run_registry, project_root=None):
        if registry is None:
            if registry_root is None:
                if project_root is None:
                    import config
                    project_root = config.PROJECT_ROOT
                registry_root = Path(project_root) / "Artifact_Registry"
            registry = ArtifactRegistry(registry_root)
        self.registry = registry
        self.run_registry = run_registry_module
        if project_root is None:
            import config
            project_root = config.PROJECT_ROOT
        self.project_root = Path(project_root).expanduser().resolve()

    def _assert_run_active(self, run_id: str) -> dict[str, Any]:
        if not isinstance(run_id, str) or not run_id.strip():
            raise RunNotActiveError("Artifact 登记必须提供有效 run_id。")
        record = self.run_registry.load_run(run_id)
        if record is None:
            raise RunNotActiveError(f"Run 不存在：{run_id}")
        if record.get("status") != "RUNNING":
            raise RunNotActiveError(
                f"Run {run_id} 当前状态为 {record.get('status')!r}，仅允许 RUNNING 状态登记。"
            )
        return record

    @staticmethod
    def _inspect_parquet(path: Path, expected_symbol: str) -> tuple[pd.DataFrame, dict[str, Any]]:
        try:
            frame = pd.read_parquet(path)
        except Exception as exc:
            raise ParquetValidationError(f"Parquet 无法读取：{path}: {exc}") from exc
        if frame.empty:
            raise ParquetValidationError(f"拒绝登记空 Parquet：{path}")
        if "trade_date" not in frame.columns:
            raise ParquetValidationError("日线 Parquet 缺少 trade_date 列。")
        if "symbol" in frame.columns:
            symbols = set(frame["symbol"].dropna().astype(str).str.zfill(6))
            if symbols and symbols != {expected_symbol}:
                raise ParquetValidationError(
                    f"文件证券代码与目标 {expected_symbol} 不一致：{sorted(symbols)}"
                )
        try:
            dates = pd.to_datetime(frame["trade_date"], errors="raise")
        except Exception as exc:
            raise ParquetValidationError("trade_date 存在无法解析的日期。") from exc
        if dates.isna().any():
            raise ParquetValidationError("trade_date 存在空值。")
        metadata = {
            "row_count": int(len(frame)),
            "min_trade_date": dates.min().date().isoformat(),
            "max_trade_date": dates.max().date().isoformat(),
            "columns": [str(column) for column in frame.columns],
            "dtypes": {str(column): str(dtype) for column, dtype in frame.dtypes.items()},
        }
        return frame, metadata

    def register_stock_daily(self, *, run_id: str, symbol: str, adjustment: str,
                             file_path: str | Path, provider: str | None = None,
                             source_api: str | None = None,
                             processing_parameters: dict[str, Any] | None = None,
                             role: str = "produced") -> dict[str, Any]:
        """Validate and register one final Parquet file, idempotently."""
        self._assert_run_active(run_id)
        symbol = str(symbol).strip().zfill(6)
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        try:
            storage_uri = path.relative_to(self.project_root).as_posix()
        except ValueError as exc:
            raise ArtifactRegistrarError(
                f"产物文件必须位于项目根目录内，无法生成稳定 storage_uri：{path}"
            ) from exc

        _, parquet_meta = self._inspect_parquet(path, symbol)
        file_hash = calculate_file_sha256(path)
        file_size = path.stat().st_size
        key = ArtifactKey.stock_daily(
            symbol=symbol, adjustment=adjustment, frequency="1d", market="CN_A_SHARE"
        )
        artifact = Artifact.create(key)
        try:
            artifact = self.registry.get_artifact(artifact.artifact_id)
        except ArtifactNotFoundError:
            artifact = self.registry.register_artifact(artifact)

        # Version metadata must describe intrinsic, deterministic file properties.
        # Call-specific parameters belong in LineageRecord, not ArtifactVersion.
        params = {
            "parquet_columns": parquet_meta["columns"],
            "parquet_dtypes": parquet_meta["dtypes"],
        }
        candidate = ArtifactVersion.create(
            artifact_id=artifact.artifact_id,
            file_sha256=file_hash,
            file_size_bytes=file_size,
            storage_uri=storage_uri,
            row_count=parquet_meta["row_count"],
            min_trade_date=parquet_meta["min_trade_date"],
            max_trade_date=parquet_meta["max_trade_date"],
            run_id=None,
            provider=provider,
            source_api=source_api,
            processing_parameters=params,
        )
        try:
            version = self.registry.get_version(candidate.version_id)
            stable_fields = (
                "artifact_id", "file_sha256", "file_size_bytes", "storage_uri",
                "row_count", "min_trade_date", "max_trade_date", "provider",
                "source_api",
            )
            mismatches = [name for name in stable_fields
                          if getattr(version, name) != getattr(candidate, name)]
            if mismatches:
                raise ArtifactVersionConflictError(
                    f"相同 version_id 的稳定元数据不一致：{mismatches}"
                )
        except VersionNotFoundError:
            version = self.registry.register_version(candidate)

        associations = self.registry.list_run_associations(run_id)
        existing = next((item for item in associations
                         if item.version_id == version.version_id), None)
        if existing is not None:
            if existing.artifact_id != artifact.artifact_id or existing.role != role:
                raise ArtifactRegistrarError(
                    "当前 Run 已存在该 Version 的不同关联，拒绝覆盖。"
                )
            association = existing
        else:
            association = self.registry.register_run_association(
                RunAssociation(
                    run_id=run_id,
                    artifact_id=artifact.artifact_id,
                    version_id=version.version_id,
                    role=role,
                )
            )

        return {
            "artifact_id": artifact.artifact_id,
            "version_id": version.version_id,
            "run_id": run_id,
            "symbol": symbol,
            "storage_uri": storage_uri,
            "file_sha256": file_hash,
            "row_count": parquet_meta["row_count"],
            "min_trade_date": parquet_meta["min_trade_date"],
            "max_trade_date": parquet_meta["max_trade_date"],
            "role": association.role,
            "status": "REGISTERED",
        }


    @staticmethod
    def _hash_directory(directory: Path) -> tuple[str, int, int]:
        """Return a deterministic content hash, total bytes and file count."""
        digest = hashlib.sha256()
        total_size = 0
        file_count = 0
        files = sorted(
            path for path in directory.rglob("*")
            if path.is_file()
        )
        if not files:
            raise ArtifactRegistrarError(f"Qlib 数据集目录为空：{directory}")

        for path in files:
            if path.is_symlink():
                raise ArtifactRegistrarError(
                    f"Qlib 数据集不允许包含符号链接：{path}"
                )
            relative = path.relative_to(directory).as_posix()
            file_hash = calculate_file_sha256(path)
            size = path.stat().st_size
            encoded = relative.encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
            digest.update(size.to_bytes(8, "big"))
            digest.update(bytes.fromhex(file_hash))
            total_size += size
            file_count += 1

        return digest.hexdigest(), total_size, file_count

    @staticmethod
    def _load_json_manifest(path: Path, label: str) -> dict[str, Any]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ArtifactRegistrarError(
                f"{label} 缺失或无法读取：{path}"
            ) from exc
        if not isinstance(value, dict):
            raise ArtifactRegistrarError(f"{label} 必须是 JSON object：{path}")
        return value

    def register_qlib_dataset(
        self,
        *,
        run_id: str,
        provider_dir: str | Path,
        source_dir: str | Path,
        adjustment: str,
        frequency: str = "1d",
        pool_fingerprint: str,
        pipeline_parameters: dict[str, Any] | None = None,
        market_provider: str | None = None,
        market_source_api: str | None = None,
        output_role: str = "produced",
    ) -> dict[str, Any]:
        """Register a validated Qlib directory and link all source versions to it.

        The Qlib directory is versioned by a deterministic hash over every
        relative file path, file size and file-content SHA-256. Source Parquet
        versions are registered/associated first; one lineage edge is then
        created from each input version to the Qlib dataset version.
        """
        self._assert_run_active(run_id)
        if output_role not in {"produced", "reused"}:
            raise ValueError("output_role 仅允许 produced 或 reused。")

        provider_dir = Path(provider_dir).expanduser().resolve()
        source_dir = Path(source_dir).expanduser().resolve()
        if not provider_dir.is_dir():
            raise FileNotFoundError(provider_dir)
        try:
            storage_uri = provider_dir.relative_to(self.project_root).as_posix()
        except ValueError as exc:
            raise ArtifactRegistrarError(
                f"Qlib 数据集必须位于项目根目录内：{provider_dir}"
            ) from exc

        from pipeline_registry import validate_qlib_provider

        valid, reason = validate_qlib_provider(provider_dir)
        if not valid:
            raise ArtifactRegistrarError(
                f"Qlib Provider 验证失败，拒绝登记：{reason}"
            )

        pipeline_manifest = self._load_json_manifest(
            provider_dir / ".pipeline_manifest.json", "Pipeline manifest"
        )
        converter_manifest = self._load_json_manifest(
            provider_dir / ".qlib_converter_manifest.json",
            "Qlib converter manifest",
        )

        expected_layer = {"": "bfq", "raw": "bfq", "bfq": "bfq",
                          "qfq": "qfq", "hfq": "hfq"}.get(
            str(adjustment).strip().lower()
        )
        if expected_layer is None:
            raise ValueError(f"不支持的复权方式：{adjustment!r}")
        if converter_manifest.get("layer") != expected_layer:
            raise ArtifactRegistrarError(
                "Qlib converter manifest 的 layer 与请求复权方式不一致。"
            )
        if pipeline_manifest.get("pool_fingerprint") != str(pool_fingerprint):
            raise ArtifactRegistrarError(
                "Pipeline manifest 的 pool_fingerprint 与登记参数不一致。"
            )
        manifest_adjustment = str(pipeline_manifest.get("adjust", "")).strip().lower()
        expected_adjustment = "" if expected_layer == "bfq" else expected_layer
        if manifest_adjustment != expected_adjustment:
            raise ArtifactRegistrarError(
                "Pipeline manifest 的 adjust 与 Qlib 数据层不一致。"
            )
        manifest_frequency = str(pipeline_manifest.get("frequency", "")).strip().lower()
        if manifest_frequency not in {"day", "daily", "1d", "d"}:
            raise ArtifactRegistrarError(
                "Pipeline manifest 的 frequency 不是日频。"
            )

        source_audit = converter_manifest.get("source_audit")
        if not isinstance(source_audit, list) or not source_audit:
            raise ArtifactRegistrarError(
                "Qlib converter manifest 缺少有效 source_audit。"
            )
        if len({item.get("symbol") for item in source_audit if isinstance(item, dict)}) != len(source_audit):
            raise ArtifactRegistrarError("Qlib source_audit 存在重复或无效证券。")

        source_results: list[dict[str, Any]] = []
        source_versions = []
        for item in source_audit:
            if not isinstance(item, dict):
                raise ArtifactRegistrarError("Qlib source_audit 条目格式无效。")
            filename = str(item.get("file", "")).strip()
            symbol = str(item.get("symbol", "")).strip().zfill(6)
            if not filename or Path(filename).name != filename:
                raise ArtifactRegistrarError(
                    f"Qlib source_audit 文件名无效：{filename!r}"
                )
            source_path = source_dir / filename
            if not source_path.is_file():
                raise ArtifactRegistrarError(
                    f"Qlib 数据集引用的源 Parquet 不存在：{source_path}"
                )

            # Preserve an existing produced/reused role for this exact source
            # version; otherwise this run consumes the pre-existing source.
            source_hash = calculate_file_sha256(source_path)
            source_key = ArtifactKey.stock_daily(
                symbol=symbol,
                adjustment=adjustment,
                frequency=frequency,
                market="CN_A_SHARE",
            )
            source_artifact_id = generate_artifact_id(source_key)
            source_version_id = generate_version_id(source_artifact_id, source_hash)
            current_associations = self.registry.list_run_associations(run_id)
            existing_association = next(
                (entry for entry in current_associations
                 if entry.version_id == source_version_id),
                None,
            )
            source_role = (
                existing_association.role if existing_association is not None
                else "consumed"
            )

            source_result = self.register_stock_daily(
                run_id=run_id,
                symbol=symbol,
                adjustment=adjustment,
                file_path=source_path,
                provider=market_provider,
                source_api=market_source_api,
                processing_parameters={
                    "frequency": frequency,
                    "source": "qlib_dataset_input",
                },
                role=source_role,
            )
            source_results.append(source_result)
            source_versions.append(source_result["version_id"])

        rows = converter_manifest.get("rows")
        calendar_days = converter_manifest.get("calendar_days")
        source_files_count = converter_manifest.get("source_files")
        if not isinstance(rows, int) or rows <= 0:
            raise ArtifactRegistrarError("Qlib converter manifest 的 rows 无效。")
        if not isinstance(calendar_days, int) or calendar_days <= 0:
            raise ArtifactRegistrarError("Qlib converter manifest 的 calendar_days 无效。")
        if source_files_count != len(source_audit):
            raise ArtifactRegistrarError(
                "Qlib converter manifest 的 source_files 与 source_audit 数量不一致。"
            )
        try:
            audited_rows = sum(int(item["rows"]) for item in source_audit)
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactRegistrarError("Qlib source_audit 的 rows 字段无效。") from exc
        if audited_rows != rows:
            raise ArtifactRegistrarError(
                "Qlib converter manifest 的 rows 与 source_audit 汇总不一致。"
            )

        min_dates = [
            str(item["start_date"]) for item in source_audit
            if item.get("start_date")
        ]
        max_dates = [
            str(item["end_date"]) for item in source_audit
            if item.get("end_date")
        ]
        if len(min_dates) != len(source_audit) or len(max_dates) != len(source_audit):
            raise ArtifactRegistrarError("Qlib source_audit 缺少日期范围。")

        directory_hash, directory_size, file_count = self._hash_directory(provider_dir)
        adjustment_key = "raw" if expected_layer == "bfq" else expected_layer
        identity = {
            "market": "CN_A_SHARE",
            "dataset": "qlib_pipeline",
            "pool_fingerprint": str(pool_fingerprint),
            "adjustment": adjustment_key,
            "frequency": frequency,
        }
        qlib_key = ArtifactKey(
            artifact_type=ArtifactType.QLIB_DATASET.value,
            identity=identity,
        )
        artifact = Artifact.create(qlib_key)
        try:
            artifact = self.registry.get_artifact(artifact.artifact_id)
        except ArtifactNotFoundError:
            artifact = self.registry.register_artifact(artifact)

        # Keep run-specific pipeline/manifest context in LineageRecord.
        # Qlib Version metadata contains only deterministic dataset properties.
        params = {
            "format": "qlib_provider",
            "directory_file_count": file_count,
        }
        candidate = ArtifactVersion.create(
            artifact_id=artifact.artifact_id,
            file_sha256=directory_hash,
            file_size_bytes=directory_size,
            storage_uri=storage_uri,
            row_count=rows,
            min_trade_date=min(min_dates),
            max_trade_date=max(max_dates),
            run_id=None,
            provider="qlib",
            source_api="qlib_converter.convert_source",
            processing_parameters=params,
        )
        try:
            version = self.registry.get_version(candidate.version_id)
            stable_fields = (
                "artifact_id", "file_sha256", "file_size_bytes", "storage_uri",
                "row_count", "min_trade_date", "max_trade_date", "provider",
                "source_api",
            )
            mismatches = [
                name for name in stable_fields
                if getattr(version, name) != getattr(candidate, name)
            ]
            if mismatches:
                raise ArtifactVersionConflictError(
                    f"相同 Qlib version_id 的稳定元数据不一致：{mismatches}"
                )
        except VersionNotFoundError:
            version = self.registry.register_version(candidate)

        current_associations = self.registry.list_run_associations(run_id)
        existing_output = next(
            (entry for entry in current_associations
             if entry.version_id == version.version_id),
            None,
        )
        if existing_output is not None:
            if existing_output.artifact_id != artifact.artifact_id or existing_output.role != output_role:
                raise ArtifactRegistrarError(
                    "当前 Run 已存在该 Qlib Version 的不同关联，拒绝覆盖。"
                )
            output_association = existing_output
        else:
            output_association = self.registry.register_run_association(
                RunAssociation(
                    run_id=run_id,
                    artifact_id=artifact.artifact_id,
                    version_id=version.version_id,
                    role=output_role,
                )
            )

        lineage_results = []
        lineage_parameters = {
            "adjustment": adjustment_key,
            "frequency": frequency,
            "pipeline": dict(pipeline_parameters or {}),
            "pipeline_manifest": {
                key: pipeline_manifest.get(key)
                for key in (
                    "pool_fingerprint", "start_date", "end_date",
                    "gap_policy", "excluded_symbols", "out_of_scope",
                    "truncation", "source_fingerprint",
                )
            },
            "converter": {
                key: converter_manifest.get(key)
                for key in ("layer", "fingerprint", "source_files", "rows", "calendar_days")
            },
        }
        for source_result in source_results:
            parent_id = source_result["version_id"]
            parameters = {
                **lineage_parameters,
                "source_symbol": source_result["symbol"],
            }
            candidate_lineage = LineageRecord.create(
                parent_version_id=parent_id,
                child_version_id=version.version_id,
                transformation="validate_clean_convert_to_qlib",
                parameters=parameters,
                run_id=run_id,
            )
            existing_lineage = next(
                (
                    item for item in self.registry.list_lineage(parent_id)
                    if item.lineage_id == candidate_lineage.lineage_id
                ),
                None,
            )
            lineage = existing_lineage or self.registry.register_lineage(
                candidate_lineage
            )
            lineage_results.append(lineage)

        run_record = self.run_registry.load_run(run_id)
        artifacts = dict((run_record or {}).get("artifacts") or {})
        for source_result in source_results:
            bucket = artifacts.setdefault(source_result["role"], [])
            if not any(
                item.get("version_id") == source_result["version_id"]
                for item in bucket if isinstance(item, dict)
            ):
                bucket.append(source_result)

        output_record = {
            "artifact_id": artifact.artifact_id,
            "version_id": version.version_id,
            "file_sha256": directory_hash,
            "storage_uri": storage_uri,
            "artifact_type": ArtifactType.QLIB_DATASET.value,
            "pool_fingerprint": str(pool_fingerprint),
            "adjustment": adjustment_key,
            "frequency": frequency,
            "row_count": rows,
            "min_trade_date": min(min_dates),
            "max_trade_date": max(max_dates),
            "file_count": file_count,
            "role": output_association.role,
            "status": "REGISTERED",
        }
        output_bucket = artifacts.setdefault(output_association.role, [])
        if not any(
            item.get("version_id") == version.version_id
            for item in output_bucket if isinstance(item, dict)
        ):
            output_bucket.append(output_record)

        lineage_bucket = artifacts.setdefault("lineage", [])
        for lineage in lineage_results:
            record = {
                "lineage_id": lineage.lineage_id,
                "parent_version_id": lineage.parent_version_id,
                "child_version_id": lineage.child_version_id,
                "transformation": lineage.transformation,
            }
            if not any(
                item.get("lineage_id") == lineage.lineage_id
                for item in lineage_bucket if isinstance(item, dict)
            ):
                lineage_bucket.append(record)

        # Run Registry 的 artifacts 汇总属于可选观测信息。
        # Artifact / Version / RunAssociation / Lineage 已分别完成持久化；
        # 此处汇总字段写入失败不应反向中断核心 Pipeline。
        run_record_update_status = "UPDATED"
        try:
            self.run_registry.update_run(run_id, {"artifacts": artifacts})
        except Exception as exc:
            run_record_update_status = "SKIPPED"
            print(
                f"[Artifact Registrar] Run artifacts 汇总写入失败，"
                f"已保留独立 Artifact/Lineage 记录：{exc}",
                flush=True,
            )

        return {
            **output_record,
            "source_versions": source_versions,
            "lineage_ids": [item.lineage_id for item in lineage_results],
            "source_count": len(source_results),
            "run_record_update_status": run_record_update_status,
        }

    def register_many(self, *, run_id: str, items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Register multiple produced stock files; failures are raised, not swallowed."""
        results = []
        for item in items:
            results.append(self.register_stock_daily(run_id=run_id, **item))
        return results
