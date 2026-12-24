"""Failure classification, retry policy and restart reconciliation for D09.4."""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping, Type

from .locks import FileLock


class RecoveryError(RuntimeError):
    pass


class RecoveryAction(str, Enum):
    REUSE_CHECKPOINT = "REUSE_CHECKPOINT"
    RETRY = "RETRY"
    REEXECUTE = "REEXECUTE"
    MARK_INTERRUPTED = "MARK_INTERRUPTED"
    BLOCK_DEPENDENTS = "BLOCK_DEPENDENTS"
    MANUAL_REVIEW = "MANUAL_REVIEW"


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded retry policy. Empty exception_types means retry any Exception."""
    max_retries: int = 0
    delay_seconds: float = 0.0
    backoff_multiplier: float = 1.0
    max_delay_seconds: float = 60.0
    exception_types: tuple[type[BaseException], ...] = ()

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries 不能小于 0。")
        if self.delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("重试延迟不能小于 0。")
        if self.backoff_multiplier < 1:
            raise ValueError("backoff_multiplier 不能小于 1。")
        if any(not isinstance(t, type) or not issubclass(t, BaseException) for t in self.exception_types):
            raise TypeError("exception_types 必须由异常类型组成。")

    def allows(self, error: BaseException, retry_number: int) -> bool:
        if retry_number > self.max_retries:
            return False
        if not self.exception_types:
            return isinstance(error, Exception)
        return isinstance(error, self.exception_types)

    def delay_for(self, retry_number: int) -> float:
        delay = self.delay_seconds * (self.backoff_multiplier ** max(0, retry_number - 1))
        return min(delay, self.max_delay_seconds)


@dataclass(frozen=True)
class RecoveryDecision:
    stage_name: str
    action: RecoveryAction
    reason: str
    previous_status: str | None = None
    checkpoint_available: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["action"] = self.action.value
        return data


@dataclass
class RecoveryReport:
    run_id: str
    inspected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    decisions: list[RecoveryDecision] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def count(self, action: RecoveryAction) -> int:
        return sum(item.action == action for item in self.decisions)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id, "inspected_at": self.inspected_at,
            "decisions": [item.to_dict() for item in self.decisions],
            "warnings": list(self.warnings),
            "summary": {action.value: self.count(action) for action in RecoveryAction},
        }


class RecoveryManager:
    """Inspect prior stage records and produce deterministic restart decisions.

    The manager does not execute business actions. A RUNNING stage found after a
    process restart is considered interrupted; a valid checkpoint takes precedence.
    """
    VERSION = 1
    TERMINAL = {"SUCCESS", "WARNING", "FAILED", "SKIPPED", "INTERRUPTED"}

    def __init__(self, run_id: str, *, journal_directory: str | Path | None = None):
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id 必须是非空字符串。")
        self.run_id = run_id
        self.journal_directory = Path(journal_directory).expanduser().resolve() if journal_directory else None

    def inspect(
        self,
        stage_records: Iterable[Mapping[str, Any]],
        *,
        checkpoint_fingerprints: Mapping[str, str] | None = None,
        expected_fingerprints: Mapping[str, str] | None = None,
        retry_failed: bool = True,
    ) -> RecoveryReport:
        """Inspect records and reuse checkpoints only on an exact fingerprint match.

        A checkpoint name alone is never sufficient evidence for reuse. The
        expected fingerprint must be supplied by the stage record or caller and
        must equal the durable checkpoint fingerprint.
        """
        checkpoints = dict(checkpoint_fingerprints or {})
        expected = dict(expected_fingerprints or {})
        report = RecoveryReport(self.run_id)
        latest: dict[str, Mapping[str, Any]] = {}
        for record in stage_records:
            name = record.get("name")
            if not isinstance(name, str) or not name:
                report.warnings.append("发现缺少有效阶段名称的历史记录，已忽略。")
                continue
            latest[name] = record
        for name, record in latest.items():
            status = str(record.get("status", "UNKNOWN")).upper()
            metadata = record.get("metadata") or {}
            expected_fp = expected.get(name)
            if expected_fp is None and isinstance(metadata, Mapping):
                expected_fp = metadata.get("fingerprint") or metadata.get("input_fingerprint")
            checkpoint_fp = checkpoints.get(name)
            has_checkpoint = bool(
                checkpoint_fp and expected_fp and checkpoint_fp == expected_fp
            )
            if has_checkpoint:
                action, reason = RecoveryAction.REUSE_CHECKPOINT, (
                    "Checkpoint 输入指纹与本次恢复所需指纹完全一致。"
                )
            elif checkpoint_fp and expected_fp and checkpoint_fp != expected_fp:
                action, reason = RecoveryAction.REEXECUTE, (
                    "Checkpoint 输入指纹不匹配，禁止复用，必须重新执行。"
                )
            elif status == "RUNNING":
                action, reason = RecoveryAction.MARK_INTERRUPTED, (
                    "Run 租约已确认失效，阶段仍处于 RUNNING，判定为中断。"
                )
            elif status == "FAILED" and retry_failed:
                action, reason = RecoveryAction.REEXECUTE, (
                    "上次执行失败且没有匹配的 Checkpoint，允许重新执行。"
                )
            elif status in {"SUCCESS", "WARNING"}:
                action, reason = RecoveryAction.MANUAL_REVIEW, (
                    "阶段已完成但没有匹配指纹的 Checkpoint；需确认输出是否持久化。"
                )
            elif status == "SKIPPED":
                action, reason = RecoveryAction.BLOCK_DEPENDENTS, (
                    "阶段上次被跳过，应在依赖条件满足后重新评估。"
                )
            elif status == "INTERRUPTED":
                action, reason = RecoveryAction.REEXECUTE, (
                    "阶段此前已标记中断，可在确认副作用安全后重新执行。"
                )
            else:
                action, reason = RecoveryAction.MANUAL_REVIEW, (
                    f"无法自动判断历史状态 {status!r}。"
                )
            report.decisions.append(
                RecoveryDecision(name, action, reason, status, has_checkpoint)
            )
        return report

    def reconcile(self, stage_records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Return copied records with stale RUNNING records closed as INTERRUPTED."""
        result: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc).isoformat()
        for original in stage_records:
            record = dict(original)
            if str(record.get("status", "")).upper() == "RUNNING":
                record["status"] = "INTERRUPTED"
                record["finished_at"] = now
                record["error"] = "Process stopped before stage completion; reconciled during recovery."
                history = list(record.get("status_history") or [])
                history.append({"from_status": "RUNNING", "to_status": "INTERRUPTED",
                                "timestamp": now, "reason": "restart_reconciliation"})
                record["status_history"] = history
            result.append(record)
        return result

    def reconcile_run(
        self,
        registry: Any,
        *,
        run_dir: str | Path,
        execution_lock_path: str | Path,
        checkpoint_store: Any | None = None,
        expected_fingerprints: Mapping[str, str] | None = None,
    ) -> tuple[dict[str, Any], RecoveryReport]:
        """Persist recovery reconciliation for an abandoned RUNNING Run.

        The caller must provide the same execution-lease lock path held by the
        live Pipeline. A zero-timeout acquisition proves that no cooperating
        process currently owns that Run lease before RUNNING stages are closed.
        """
        with FileLock(execution_lock_path, timeout=0.0):
            record = registry.load_run(self.run_id, run_dir=run_dir)
            if record is None:
                raise RecoveryError(f"Run 不存在：{self.run_id}")
            if str(record.get("status", "")).upper() != "RUNNING":
                raise RecoveryError(
                    f"Run 当前状态为 {record.get('status')!r}，只允许恢复 RUNNING Run。"
                )
            checkpoint_fingerprints = {}
            if checkpoint_store is not None:
                checkpoint_fingerprints = {
                    item["name"]: item["fingerprint"]
                    for item in checkpoint_store.list()
                    if isinstance(item.get("name"), str)
                    and isinstance(item.get("fingerprint"), str)
                }
            report = self.inspect(
                record.get("stages", []),
                checkpoint_fingerprints=checkpoint_fingerprints,
                expected_fingerprints=expected_fingerprints,
            )
            reconciled = self.reconcile(record.get("stages", []))
            # Reconcile stages and close the parent Run in one registry
            # read-modify-write transaction. A recovered Run is terminal;
            # resumption, if permitted, must create a new Run linked to this one.
            if hasattr(registry, "complete_run"):
                updated = registry.complete_run(
                    self.run_id,
                    status="INTERRUPTED",
                    error="Run lease expired; stale stages reconciled during recovery.",
                    stages=reconciled,
                    run_dir=run_dir,
                )
            else:  # compatibility with minimal registry adapters
                registry.update_run(self.run_id, {"stages": reconciled}, run_dir=run_dir)
                updated = registry.load_run(self.run_id, run_dir=run_dir)
            if self.journal_directory is not None:
                self.save_report(report)
            return updated, report

    def save_report(self, report: RecoveryReport) -> Path:
        if report.run_id != self.run_id:
            raise RecoveryError("RecoveryReport.run_id 与 RecoveryManager.run_id 不一致。")
        if self.journal_directory is None:
            raise RecoveryError("未配置 journal_directory，无法持久化恢复报告。")
        self.journal_directory.mkdir(parents=True, exist_ok=True)
        target = self.journal_directory / f"{self.run_id}.recovery.json"
        temp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.journal_directory,
                                             prefix=f".{self.run_id}_", suffix=".tmp", delete=False) as stream:
                temp = Path(stream.name)
                json.dump({"schema_version": self.VERSION, **report.to_dict()}, stream,
                          ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, target)
            temp = None
            return target
        except (OSError, TypeError, ValueError) as exc:
            raise RecoveryError(f"恢复报告写入失败：{exc}") from exc
        finally:
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
