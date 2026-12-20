"""Typed contracts for user-managed data source connections."""
from __future__ import annotations

import re
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

SOURCE_CATEGORIES = ("market", "universe", "calendar", "metadata")
_SOURCE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{2,79}$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_source_id(value: str) -> str:
    value = str(value).strip()
    if not _SOURCE_ID_RE.fullmatch(value):
        raise ValueError("source_id must be 3-80 chars: letters, digits, dot, underscore or hyphen.")
    return value


def validate_category(value: str) -> str:
    value = str(value).strip().lower()
    if value not in SOURCE_CATEGORIES:
        raise ValueError(f"category must be one of {SOURCE_CATEGORIES}.")
    return value


def validate_env_mapping(value: dict[str, str] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for option_name, env_name in (value or {}).items():
        option_name = str(option_name).strip()
        env_name = str(env_name).strip()
        if not option_name:
            raise ValueError("credential option names cannot be empty.")
        if not _ENV_NAME_RE.fullmatch(env_name):
            raise ValueError(f"Invalid environment variable name: {env_name!r}.")
        result[option_name] = env_name
    return result


@dataclass(frozen=True)
class SourceRuntimePolicy:
    """Per-source operational policy; enforced by source-aware clients."""

    timeout_seconds: float = 30.0
    max_retries: int = 3
    retry_backoff_seconds: float = 1.0
    rate_limit_per_second: float | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(float(self.timeout_seconds)) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and > 0.")
        if self.max_retries < 0 or self.max_retries > 20:
            raise ValueError("max_retries must be between 0 and 20.")
        if not math.isfinite(float(self.retry_backoff_seconds)) or self.retry_backoff_seconds < 0:
            raise ValueError("retry_backoff_seconds must be finite and >= 0.")
        if self.rate_limit_per_second is not None and (
            not math.isfinite(float(self.rate_limit_per_second)) or self.rate_limit_per_second <= 0
        ):
            raise ValueError("rate_limit_per_second must be finite and > 0 when provided.")

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> "SourceRuntimePolicy":
        return cls(**(value or {}))


@dataclass(frozen=True)
class DataSourceDefinition:
    source_id: str
    name: str
    category: str
    provider: str
    enabled: bool = True
    is_default: bool = False
    options: dict[str, Any] = field(default_factory=dict)
    credential_env: dict[str, str] = field(default_factory=dict)
    runtime: SourceRuntimePolicy = field(default_factory=SourceRuntimePolicy)
    tags: tuple[str, ...] = ()
    description: str = ""
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_id", validate_source_id(self.source_id))
        object.__setattr__(self, "category", validate_category(self.category))
        provider = str(self.provider).strip().lower()
        if not provider:
            raise ValueError("provider cannot be empty.")
        object.__setattr__(self, "provider", provider)
        name = str(self.name).strip()
        if not name:
            raise ValueError("name cannot be empty.")
        object.__setattr__(self, "name", name)
        if not isinstance(self.options, dict):
            raise ValueError("options must be a dictionary.")
        if not isinstance(self.runtime, SourceRuntimePolicy):
            object.__setattr__(self, "runtime", SourceRuntimePolicy.from_dict(self.runtime))
        object.__setattr__(self, "credential_env", validate_env_mapping(self.credential_env))
        object.__setattr__(self, "tags", tuple(str(x).strip() for x in self.tags if str(x).strip()))

    def to_dict(self, *, redact_credentials: bool = True) -> dict[str, Any]:
        result = asdict(self)
        result["tags"] = list(self.tags)
        if redact_credentials:
            # Environment variable names are references, never secret values.
            result["credential_env"] = dict(self.credential_env)
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "DataSourceDefinition":
        data = dict(value)
        data["runtime"] = SourceRuntimePolicy.from_dict(data.get("runtime"))
        data["tags"] = tuple(data.get("tags", ()))
        return cls(**data)

    def public_dict(self) -> dict[str, Any]:
        """Safe representation for UI/API responses; never contains secret values."""
        return self.to_dict(redact_credentials=True)


@dataclass(frozen=True)
class SourceTestResult:
    source_id: str
    status: Literal["READY", "INITIALIZED", "FAILED"]
    message: str
    checked_at: str = field(default_factory=utc_now)
    live_probe_performed: bool = False
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
