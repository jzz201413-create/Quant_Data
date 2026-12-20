"""Pure state-transition rules for Run and Stage execution."""
from __future__ import annotations

from typing import TypeVar

from .models import RunStatus, StageStatus, StatusCategory, StatusTransition


class InvalidStateTransitionError(ValueError):
    """Raised when a requested execution state transition is not permitted."""


_RUN_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.CREATED: frozenset({RunStatus.RUNNING, RunStatus.INTERRUPTED}),
    RunStatus.RUNNING: frozenset({
        RunStatus.SUCCESS, RunStatus.WARNING, RunStatus.BLOCKED,
        RunStatus.FAILED, RunStatus.INTERRUPTED, RunStatus.UNKNOWN,
    }),
}

_STAGE_TRANSITIONS: dict[StageStatus, frozenset[StageStatus]] = {
    StageStatus.PENDING: frozenset({StageStatus.RUNNING, StageStatus.SKIPPED}),
    StageStatus.RUNNING: frozenset({
        StageStatus.SUCCESS, StageStatus.WARNING, StageStatus.FAILED,
        StageStatus.INTERRUPTED,
    }),
}

_LEGACY_STATUS_MAP: dict[str, StatusCategory] = {
    "CREATED": StatusCategory.CREATED,
    "RUNNING": StatusCategory.RUNNING,
    "PASS": StatusCategory.SUCCESS,
    "SUCCESS": StatusCategory.SUCCESS,
    "REUSED": StatusCategory.SUCCESS,
    "WARNING": StatusCategory.WARNING,
    "BLOCKED": StatusCategory.BLOCKED,
    "COLLECTION_REQUIRED": StatusCategory.BLOCKED,
    "COLLECTION_UNAVAILABLE": StatusCategory.BLOCKED,
    "BLOCKED_FIRST_VALIDATION": StatusCategory.BLOCKED,
    "BLOCKED_SECOND_VALIDATION": StatusCategory.BLOCKED,
    "STAGING_EMPTY": StatusCategory.BLOCKED,
    "CLEANING_EMPTY": StatusCategory.BLOCKED,
    "FAILED": StatusCategory.FAILED,
    "INTERRUPTED": StatusCategory.INTERRUPTED,
}


def category_for_legacy_status(status: str) -> StatusCategory:
    """Map legacy Pipeline status strings without rewriting their originals."""
    if not isinstance(status, str) or not status.strip():
        raise ValueError("status 必须是非空字符串。")
    return _LEGACY_STATUS_MAP.get(status.strip().upper(), StatusCategory.UNKNOWN)


def _coerce_enum(value: str | RunStatus | StageStatus, enum_type):
    try:
        return value if isinstance(value, enum_type) else enum_type(value)
    except (TypeError, ValueError) as exc:
        raise InvalidStateTransitionError(
            f"未知状态 {value!r}，期望 {enum_type.__name__}。"
        ) from exc


def transition_run(
    current: str | RunStatus,
    target: str | RunStatus,
    *,
    reason: str | None = None,
    timestamp: str | None = None,
) -> StatusTransition:
    current_status = _coerce_enum(current, RunStatus)
    target_status = _coerce_enum(target, RunStatus)
    allowed = _RUN_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise InvalidStateTransitionError(
            f"非法 Run 状态转换：{current_status.value} -> {target_status.value}。"
        )
    event = StatusTransition.now(current_status.value, target_status.value, reason)
    if timestamp is not None:
        event = StatusTransition(current_status.value, target_status.value, timestamp, reason)
    return event


def transition_stage(
    current: str | StageStatus,
    target: str | StageStatus,
    *,
    reason: str | None = None,
    timestamp: str | None = None,
) -> StatusTransition:
    current_status = _coerce_enum(current, StageStatus)
    target_status = _coerce_enum(target, StageStatus)
    allowed = _STAGE_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise InvalidStateTransitionError(
            f"非法 Stage 状态转换：{current_status.value} -> {target_status.value}。"
        )
    event = StatusTransition.now(current_status.value, target_status.value, reason)
    if timestamp is not None:
        event = StatusTransition(current_status.value, target_status.value, timestamp, reason)
    return event
