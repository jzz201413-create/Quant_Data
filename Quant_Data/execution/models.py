"""Typed execution models used by D09.1.

The models deliberately contain no persistence or pipeline-specific logic.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class _StringEnum(str, Enum):
    def __str__(self) -> str:
        return self.value


class RunStatus(_StringEnum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"
    UNKNOWN = "UNKNOWN"


class StageStatus(_StringEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    INTERRUPTED = "INTERRUPTED"


class StatusCategory(_StringEnum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    INTERRUPTED = "INTERRUPTED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class StatusTransition:
    """An immutable, JSON-serializable state transition event."""

    from_status: str | None
    to_status: str
    timestamp: str
    reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.to_status, str) or not self.to_status:
            raise ValueError("to_status 必须是非空字符串。")
        if self.from_status is not None and not isinstance(self.from_status, str):
            raise TypeError("from_status 必须是字符串或 None。")
        if self.reason is not None and not isinstance(self.reason, str):
            raise TypeError("reason 必须是字符串或 None。")
        try:
            parsed = datetime.fromisoformat(self.timestamp)
        except (TypeError, ValueError) as exc:
            raise ValueError("timestamp 必须是有效 ISO 8601 时间戳。") from exc
        if parsed.tzinfo is None:
            raise ValueError("timestamp 必须包含时区信息。")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def now(
        cls,
        from_status: str | None,
        to_status: str,
        reason: str | None = None,
    ) -> "StatusTransition":
        return cls(
            from_status=from_status,
            to_status=to_status,
            timestamp=datetime.now(timezone.utc).isoformat(),
            reason=reason,
        )
