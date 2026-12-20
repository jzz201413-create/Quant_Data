"""Typed contracts for target-format conversion and output dataset records."""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

_ADJUSTMENT_ALIASES = {"": "raw", "bfq": "raw", "none": "raw", "unadjusted": "raw"}
_TARGET_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_adjustment(value: str) -> str:
    normalized = str(value).strip().lower()
    normalized = _ADJUSTMENT_ALIASES.get(normalized, normalized)
    if normalized not in {"raw", "qfq", "hfq"}:
        raise ValueError("adjustment must be one of: raw, qfq, hfq")
    return normalized


def validate_target_id(value: str) -> str:
    value = str(value).strip().lower()
    if not _TARGET_ID_RE.fullmatch(value):
        raise ValueError("target_id must be 2-64 lowercase letters, digits, '.', '_' or '-'.")
    return value


@dataclass(frozen=True)
class OutputRequest:
    target_id: str
    source_dir: str
    adjustment: str = "raw"
    output_path: str | None = None
    options: dict[str, Any] = field(default_factory=dict)
    overwrite: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "target_id", validate_target_id(self.target_id))
        if not str(self.source_dir).strip():
            raise ValueError("source_dir cannot be empty")
        object.__setattr__(self, "adjustment", normalize_adjustment(self.adjustment))
        if self.output_path is not None and not str(self.output_path).strip():
            raise ValueError("output_path must be None or a non-empty path")
        if not isinstance(self.options, dict):
            raise ValueError("options must be a dictionary")


@dataclass(frozen=True)
class TargetConversionResult:
    target_id: str
    status: str
    files: int
    rows: int | None = None
    instruments: int | None = None
    dates: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in {"CONVERTED", "SKIPPED"}:
            raise ValueError("status must be CONVERTED or SKIPPED")
        for name in ("files", "rows", "instruments", "dates"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, int) or value < 0):
                raise ValueError(f"{name} must be a non-negative integer or None")


@dataclass(frozen=True)
class OutputDatasetRecord:
    dataset_id: str
    target_id: str
    source_path: str
    output_path: str
    adjustment: str
    source_fingerprint: str
    output_fingerprint: str
    status: str = "READY"
    file_count: int = 0
    row_count: int | None = None
    instrument_count: int | None = None
    date_count: int | None = None
    adapter_metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now)
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.dataset_id:
            object.__setattr__(self, "dataset_id", uuid4().hex)
        object.__setattr__(self, "target_id", validate_target_id(self.target_id))
        object.__setattr__(self, "adjustment", normalize_adjustment(self.adjustment))
        if self.status != "READY":
            raise ValueError("Only READY output datasets may be registered")
        if self.file_count < 1:
            raise ValueError("file_count must be >= 1")
        for value in (self.row_count, self.instrument_count, self.date_count):
            if value is not None and value < 0:
                raise ValueError("dataset counts cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "OutputDatasetRecord":
        return cls(**dict(value))
