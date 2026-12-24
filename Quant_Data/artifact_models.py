"""
Quant_Data — Artifact data models (D08.1)

This module defines immutable-ish, JSON-serializable metadata models.
It deliberately performs no registry I/O and does not modify project data.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Mapping


MODEL_SCHEMA_VERSION = "1.0"
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_SYMBOL_RE = re.compile(r"^[0-9]{6}$")


class ArtifactModelError(ValueError):
    """Base exception for invalid Artifact model data."""


class ArtifactType(str, Enum):
    STOCK_DAILY = "stock_daily"
    QLIB_DATASET = "qlib_dataset"


class Adjustment(str, Enum):
    RAW = "raw"
    QFQ = "qfq"
    HFQ = "hfq"


class Frequency(str, Enum):
    DAILY = "1d"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_timestamp(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ArtifactModelError(f"{field_name} 必须是非空 ISO 8601 时间戳。")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ArtifactModelError(f"{field_name} 不是有效 ISO 8601 时间戳。") from exc
    if parsed.tzinfo is None:
        raise ArtifactModelError(f"{field_name} 必须包含时区信息。")
    return value


def _validate_date(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ArtifactModelError(f"{field_name} 必须是 YYYY-MM-DD 字符串或 None。")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ArtifactModelError(f"{field_name} 必须采用 YYYY-MM-DD 格式。") from exc
    if parsed.strftime("%Y-%m-%d") != value:
        raise ArtifactModelError(f"{field_name} 必须采用 YYYY-MM-DD 格式。")
    return value


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ArtifactModelError("身份字段或参数必须能够编码为标准 JSON。") from exc


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _require_non_empty_string(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ArtifactModelError(f"{field_name} 必须是非空字符串。")
    return value.strip()


def _normalize_adjustment(value: str) -> str:
    normalized = str(value).strip().lower()
    aliases = {"bfq": "raw", "none": "raw", "unadjusted": "raw"}
    normalized = aliases.get(normalized, normalized)
    if normalized not in {item.value for item in Adjustment}:
        raise ArtifactModelError(
            f"不支持的 adjustment：{value!r}；允许 raw/qfq/hfq。"
        )
    return normalized


def _normalize_frequency(value: str) -> str:
    normalized = str(value).strip().lower()
    aliases = {"day": "1d", "daily": "1d", "d": "1d"}
    normalized = aliases.get(normalized, normalized)
    if normalized not in {item.value for item in Frequency}:
        raise ArtifactModelError(f"不支持的 frequency：{value!r}；当前仅支持 1d。")
    return normalized


@dataclass(frozen=True)
class ArtifactKey:
    """
    Stable logical identity for an artifact.

    For stock_daily, identity must contain market, symbol, adjustment and frequency.
    Other artifact types can use their own JSON-compatible identity fields.
    """

    artifact_type: str
    identity: Mapping[str, Any]

    def __post_init__(self) -> None:
        artifact_type = _require_non_empty_string(self.artifact_type, "artifact_type")
        if artifact_type not in {item.value for item in ArtifactType}:
            raise ArtifactModelError(f"不支持的 artifact_type：{artifact_type!r}")

        if not isinstance(self.identity, Mapping) or not self.identity:
            raise ArtifactModelError("identity 必须是非空 Mapping。")

        identity = dict(self.identity)
        if artifact_type == ArtifactType.STOCK_DAILY.value:
            required = {"market", "symbol", "adjustment", "frequency"}
            missing = required - identity.keys()
            extra = identity.keys() - required
            if missing:
                raise ArtifactModelError(f"stock_daily identity 缺少字段：{sorted(missing)}")
            if extra:
                raise ArtifactModelError(f"stock_daily identity 包含未定义字段：{sorted(extra)}")

            identity["market"] = _require_non_empty_string(identity["market"], "market").upper()
            symbol = str(identity["symbol"]).strip()
            if not _SYMBOL_RE.fullmatch(symbol):
                raise ArtifactModelError("A 股 symbol 必须是六位数字字符串。")
            identity["symbol"] = symbol
            identity["adjustment"] = _normalize_adjustment(identity["adjustment"])
            identity["frequency"] = _normalize_frequency(identity["frequency"])

        # Validate JSON compatibility and reject NaN/Infinity.
        _canonical_json(identity)
        object.__setattr__(self, "artifact_type", artifact_type)
        object.__setattr__(self, "identity", identity)

    @classmethod
    def stock_daily(
        cls,
        symbol: str,
        adjustment: str,
        frequency: str = "1d",
        market: str = "CN_A_SHARE",
    ) -> "ArtifactKey":
        return cls(
            artifact_type=ArtifactType.STOCK_DAILY.value,
            identity={
                "market": market,
                "symbol": symbol,
                "adjustment": adjustment,
                "frequency": frequency,
            },
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_type": self.artifact_type,
            "identity": dict(self.identity),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ArtifactKey":
        if not isinstance(data, Mapping):
            raise ArtifactModelError("ArtifactKey 数据必须是 Mapping。")
        return cls(
            artifact_type=data.get("artifact_type"),
            identity=data.get("identity"),
        )

    @property
    def canonical_key(self) -> str:
        return _canonical_json(self.to_dict())


def generate_artifact_id(key: ArtifactKey) -> str:
    """Generate a stable ID from the canonical logical key."""
    if not isinstance(key, ArtifactKey):
        raise TypeError("key 必须是 ArtifactKey。")
    return _sha256_text(key.canonical_key)


@dataclass(frozen=True)
class Artifact:
    artifact_id: str
    key: ArtifactKey
    created_at: str = field(default_factory=_utc_now_iso)
    schema_version: str = MODEL_SCHEMA_VERSION

    def __post_init__(self) -> None:
        expected = generate_artifact_id(self.key)
        if self.artifact_id != expected:
            raise ArtifactModelError("artifact_id 与 key 不匹配。")
        _validate_timestamp(self.created_at, "created_at")
        _require_non_empty_string(self.schema_version, "schema_version")

    @classmethod
    def create(cls, key: ArtifactKey, created_at: str | None = None) -> "Artifact":
        return cls(
            artifact_id=generate_artifact_id(key),
            key=key,
            created_at=created_at or _utc_now_iso(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "key": self.key.to_dict(),
            "created_at": self.created_at,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Artifact":
        return cls(
            artifact_id=data["artifact_id"],
            key=ArtifactKey.from_dict(data["key"]),
            created_at=data["created_at"],
            schema_version=data.get("schema_version", MODEL_SCHEMA_VERSION),
        )


def calculate_file_sha256(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Calculate SHA-256 over file bytes without loading the whole file into memory."""
    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise FileNotFoundError(file_path)
    if not file_path.is_file():
        raise ArtifactModelError(f"目标不是普通文件：{file_path}")
    if not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ArtifactModelError("chunk_size 必须是正整数。")

    digest = hashlib.sha256()
    with file_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def generate_version_id(artifact_id: str, file_sha256: str) -> str:
    """Same artifact + same file bytes always maps to the same version ID."""
    if not _HASH_RE.fullmatch(str(artifact_id)):
        raise ArtifactModelError("artifact_id 必须是 64 位小写 SHA-256。")
    if not _HASH_RE.fullmatch(str(file_sha256)):
        raise ArtifactModelError("file_sha256 必须是 64 位小写 SHA-256。")
    return _sha256_text(f"{artifact_id}:{file_sha256}")


@dataclass(frozen=True)
class ArtifactVersion:
    version_id: str
    artifact_id: str
    file_sha256: str
    file_size_bytes: int
    storage_uri: str
    created_at: str = field(default_factory=_utc_now_iso)
    row_count: int | None = None
    min_trade_date: str | None = None
    max_trade_date: str | None = None
    run_id: str | None = None
    provider: str | None = None
    source_api: str | None = None
    processing_parameters: Mapping[str, Any] = field(default_factory=dict)
    schema_version: str = MODEL_SCHEMA_VERSION

    def __post_init__(self) -> None:
        expected = generate_version_id(self.artifact_id, self.file_sha256)
        if self.version_id != expected:
            raise ArtifactModelError("version_id 与 artifact_id/file_sha256 不匹配。")
        if not isinstance(self.file_size_bytes, int) or self.file_size_bytes < 0:
            raise ArtifactModelError("file_size_bytes 必须是非负整数。")
        if self.row_count is not None and (
            not isinstance(self.row_count, int) or self.row_count < 0
        ):
            raise ArtifactModelError("row_count 必须是非负整数或 None。")
        _require_non_empty_string(self.storage_uri, "storage_uri")
        _validate_timestamp(self.created_at, "created_at")
        _validate_date(self.min_trade_date, "min_trade_date")
        _validate_date(self.max_trade_date, "max_trade_date")
        if self.min_trade_date and self.max_trade_date:
            if self.min_trade_date > self.max_trade_date:
                raise ArtifactModelError("min_trade_date 不能晚于 max_trade_date。")
        for name, value in (("run_id", self.run_id), ("provider", self.provider),
                            ("source_api", self.source_api)):
            if value is not None:
                _require_non_empty_string(value, name)
        if not isinstance(self.processing_parameters, Mapping):
            raise ArtifactModelError("processing_parameters 必须是 Mapping。")
        _canonical_json(dict(self.processing_parameters))
        _require_non_empty_string(self.schema_version, "schema_version")

    @classmethod
    def create(
        cls,
        artifact_id: str,
        file_sha256: str,
        file_size_bytes: int,
        storage_uri: str,
        **metadata: Any,
    ) -> "ArtifactVersion":
        return cls(
            version_id=generate_version_id(artifact_id, file_sha256),
            artifact_id=artifact_id,
            file_sha256=file_sha256,
            file_size_bytes=file_size_bytes,
            storage_uri=storage_uri,
            **metadata,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "version_id": self.version_id,
            "artifact_id": self.artifact_id,
            "file_sha256": self.file_sha256,
            "file_size_bytes": self.file_size_bytes,
            "storage_uri": self.storage_uri,
            "row_count": self.row_count,
            "min_trade_date": self.min_trade_date,
            "max_trade_date": self.max_trade_date,
            "created_at": self.created_at,
            "run_id": self.run_id,
            "provider": self.provider,
            "source_api": self.source_api,
            "processing_parameters": dict(self.processing_parameters),
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ArtifactVersion":
        return cls(**dict(data))


@dataclass(frozen=True)
class LineageRecord:
    lineage_id: str
    parent_version_id: str
    child_version_id: str
    transformation: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    run_id: str | None = None
    created_at: str = field(default_factory=_utc_now_iso)
    schema_version: str = MODEL_SCHEMA_VERSION

    def __post_init__(self) -> None:
        for name, value in (
            ("parent_version_id", self.parent_version_id),
            ("child_version_id", self.child_version_id),
            ("transformation", self.transformation),
        ):
            _require_non_empty_string(value, name)
        if self.parent_version_id == self.child_version_id:
            raise ArtifactModelError("Lineage 不允许 parent 和 child 指向同一版本。")
        if not isinstance(self.parameters, Mapping):
            raise ArtifactModelError("parameters 必须是 Mapping。")
        _canonical_json(dict(self.parameters))
        if self.run_id is not None:
            _require_non_empty_string(self.run_id, "run_id")
        _validate_timestamp(self.created_at, "created_at")
        _require_non_empty_string(self.schema_version, "schema_version")
        expected = _sha256_text(_canonical_json({
            "parent_version_id": self.parent_version_id,
            "child_version_id": self.child_version_id,
            "transformation": self.transformation,
            "parameters": dict(self.parameters),
            "run_id": self.run_id,
        }))
        if self.lineage_id != expected:
            raise ArtifactModelError("lineage_id 与血缘关系内容不匹配。")

    @classmethod
    def create(
        cls,
        parent_version_id: str,
        child_version_id: str,
        transformation: str,
        parameters: Mapping[str, Any] | None = None,
        run_id: str | None = None,
        created_at: str | None = None,
    ) -> "LineageRecord":
        params = dict(parameters or {})
        identity = {
            "parent_version_id": parent_version_id,
            "child_version_id": child_version_id,
            "transformation": transformation,
            "parameters": params,
            "run_id": run_id,
        }
        return cls(
            lineage_id=_sha256_text(_canonical_json(identity)),
            parent_version_id=parent_version_id,
            child_version_id=child_version_id,
            transformation=transformation,
            parameters=params,
            run_id=run_id,
            created_at=created_at or _utc_now_iso(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "lineage_id": self.lineage_id,
            "parent_version_id": self.parent_version_id,
            "child_version_id": self.child_version_id,
            "transformation": self.transformation,
            "parameters": dict(self.parameters),
            "run_id": self.run_id,
            "created_at": self.created_at,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "LineageRecord":
        return cls(**dict(data))


@dataclass(frozen=True)
class RunAssociation:
    """Many-to-many association between a D07 run and an Artifact Version."""

    run_id: str
    artifact_id: str
    version_id: str
    role: str = "produced"
    created_at: str = field(default_factory=_utc_now_iso)
    schema_version: str = MODEL_SCHEMA_VERSION

    def __post_init__(self) -> None:
        for name, value in (
            ("run_id", self.run_id),
            ("artifact_id", self.artifact_id),
            ("version_id", self.version_id),
            ("role", self.role),
            ("schema_version", self.schema_version),
        ):
            _require_non_empty_string(value, name)
        _validate_timestamp(self.created_at, "created_at")

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "artifact_id": self.artifact_id,
            "version_id": self.version_id,
            "role": self.role,
            "created_at": self.created_at,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RunAssociation":
        return cls(**dict(data))


__all__ = [
    "MODEL_SCHEMA_VERSION",
    "ArtifactModelError",
    "ArtifactType",
    "Adjustment",
    "Frequency",
    "ArtifactKey",
    "Artifact",
    "ArtifactVersion",
    "LineageRecord",
    "RunAssociation",
    "generate_artifact_id",
    "generate_version_id",
    "calculate_file_sha256",
]
