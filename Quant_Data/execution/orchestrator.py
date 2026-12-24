"""Runtime stage orchestration for Quant_Data pipelines.

The orchestrator owns stage lifecycle, ordering metadata, dependency checks,
execution timing and observer notifications. It does not own Run persistence.
"""
from __future__ import annotations

import time
import uuid
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping

from .models import StageStatus
from .state_machine import InvalidStateTransitionError, transition_stage
from .checkpoints import CheckpointStore, canonical_fingerprint
from .recovery import RetryPolicy, RecoveryManager, RecoveryReport
from .locks import ResourceLockManager


class StageOrchestrationError(RuntimeError):
    """Base error raised by the stage orchestrator."""


class StageAlreadyActiveError(StageOrchestrationError):
    pass


class StageNotFoundError(StageOrchestrationError):
    pass


class StageDependencyError(StageOrchestrationError):
    pass


class CheckpointPersistenceError(StageOrchestrationError):
    """Business action succeeded, but its durable checkpoint could not be saved."""
    pass


@dataclass(frozen=True)
class StageToken:
    stage_id: str
    name: str
    started_perf: float
    started_at: str


@dataclass(frozen=True)
class StageSpec:
    """Declarative stage definition for DAG validation and execution."""
    name: str
    action: Callable[["StageContext"], Any]
    depends_on: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)
    fingerprint: Callable[["StageContext"], str] | None = None
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    resources: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("StageSpec.name 必须是非空字符串。")
        if not callable(self.action):
            raise TypeError("StageSpec.action 必须可调用。")
        if self.fingerprint is not None and not callable(self.fingerprint):
            raise TypeError("StageSpec.fingerprint 必须可调用或为 None。")
        if not isinstance(self.retry_policy, RetryPolicy):
            raise TypeError("retry_policy 必须是 RetryPolicy。")
        if isinstance(self.depends_on, str):
            raise TypeError("depends_on 必须是字符串序列，不能直接传字符串。")
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError(f"Stage {self.name!r} 存在重复依赖。")
        if isinstance(self.resources, str) or len(set(self.resources)) != len(self.resources):
            raise ValueError("resources 必须是无重复项的字符串序列。")
        if any(not isinstance(item, str) or not item.strip() for item in self.resources):
            raise ValueError("resources 中的资源名必须是非空字符串。")


@dataclass
class StageContext:
    run_id: str | None = None
    state: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class StageOutcome:
    name: str
    status: str
    result: Any = None
    error: str | None = None
    stage_id: str | None = None
    cached: bool = False

    @property
    def successful(self) -> bool:
        return self.status in {StageStatus.SUCCESS.value, StageStatus.WARNING.value}


class StageOrchestrator:
    """Manage sequential stage lifecycle and optionally execute a DAG.

    `start_stage`/`finish_stage` support existing imperative pipelines.
    `register`/`execute_all` support new declarative pipelines.
    """
    TERMINAL = {"SUCCESS", "WARNING", "FAILED", "SKIPPED", "INTERRUPTED"}

    def __init__(self, *, run_id: str | None = None,
                 on_change: Callable[[list[dict[str, Any]]], None] | None = None,
                 lock_manager: ResourceLockManager | None = None):
        self.run_id = run_id
        self.records: list[dict[str, Any]] = []
        self._active: dict[str, StageToken] = {}
        self._specs: dict[str, StageSpec] = {}
        self._outcomes: dict[str, StageOutcome] = {}
        self._on_change = on_change
        self.observer_errors: list[str] = []
        self.lock_manager = lock_manager
        self._execution_started = False

    def _notify(self) -> None:
        if self._on_change is None:
            return
        try:
            self._on_change(self.records)
        except Exception as exc:  # telemetry must not break business execution
            self.observer_errors.append(f"{type(exc).__name__}: {exc}")

    def start_stage(self, name: str, *, detail: str = "", metadata: Mapping[str, Any] | None = None) -> StageToken:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("阶段名称必须是非空字符串。")
        if self._active:
            active_names = ", ".join(token.name for token in self._active.values())
            raise StageAlreadyActiveError(f"已有阶段正在运行：{active_names}；不能并行启动 {name!r}。")
        if any(r["name"] == name and r["status"] == "RUNNING" for r in self.records):
            raise StageAlreadyActiveError(f"阶段 {name!r} 已经处于 RUNNING。")
        now = datetime.now(timezone.utc).isoformat()
        token = StageToken(uuid.uuid4().hex, name, time.perf_counter(), now)
        record = {
            "stage_id": token.stage_id, "name": name, "status": StageStatus.RUNNING.value,
            "started_at": now, "finished_at": None, "duration_seconds": None,
            "detail": str(detail) if detail else "", "error": None,
            "metadata": dict(metadata or {}), "status_history": [
                {"from_status": StageStatus.PENDING.value, "to_status": StageStatus.RUNNING.value,
                 "timestamp": now, "reason": None}
            ],
        }
        self.records.append(record)
        self._active[token.stage_id] = token
        self._notify()
        return token

    def _get_record(self, token: StageToken) -> dict[str, Any]:
        if not isinstance(token, StageToken):
            raise TypeError("token 必须是 StageToken。")
        for record in self.records:
            if record["stage_id"] == token.stage_id:
                return record
        raise StageNotFoundError(f"找不到阶段记录：{token.stage_id}")

    def finish_stage(self, token: StageToken, status: str = "SUCCESS", *, detail: str = "", error: Any = None) -> float:
        target = str(status).upper()
        if target not in self.TERMINAL - {"SKIPPED"}:
            raise ValueError(f"不支持的阶段终态：{status!r}")
        record = self._get_record(token)
        if record["status"] != StageStatus.RUNNING.value:
            raise InvalidStateTransitionError(f"阶段 {record['name']!r} 已结束，不能再次完成。")
        reason = str(error) if error is not None else (str(detail) if detail else None)
        event = transition_stage(StageStatus.RUNNING, target, reason=reason)
        elapsed = max(0.0, time.perf_counter() - token.started_perf)
        record.update({"status": target, "finished_at": event.timestamp,
                       "duration_seconds": round(elapsed, 6),
                       "detail": str(detail) if detail else record.get("detail", ""),
                       "error": str(error) if error is not None else None})
        record["status_history"].append(event.to_dict())
        self._active.pop(token.stage_id, None)
        self._notify()
        return elapsed

    def fail_stage(self, token: StageToken, error: Any) -> float:
        return self.finish_stage(token, "FAILED", error=error)

    def skip_stage(self, name: str, *, reason: str = "") -> dict[str, Any]:
        if self._active:
            raise StageAlreadyActiveError("存在运行中的阶段，不能插入 SKIPPED 阶段。")
        now = datetime.now(timezone.utc).isoformat()
        event = transition_stage(StageStatus.PENDING, StageStatus.SKIPPED, reason=reason or None)
        record = {"stage_id": uuid.uuid4().hex, "name": name, "status": "SKIPPED",
                  "started_at": now, "finished_at": now, "duration_seconds": 0.0,
                  "detail": reason, "error": None, "metadata": {},
                  "status_history": [event.to_dict()]}
        self.records.append(record)
        self._notify()
        return record

    @contextmanager
    def stage(self, name: str, *, metadata: Mapping[str, Any] | None = None):
        token = self.start_stage(name, metadata=metadata)
        try:
            yield token
        except BaseException as exc:
            self.fail_stage(token, exc)
            raise
        else:
            self.finish_stage(token, "SUCCESS")

    def register(self, spec: StageSpec) -> None:
        if not isinstance(spec, StageSpec):
            raise TypeError("spec 必须是 StageSpec。")
        if spec.name in self._specs:
            raise ValueError(f"重复注册阶段：{spec.name}")
        self._specs[spec.name] = spec

    def validate_plan(self) -> tuple[str, ...]:
        for spec in self._specs.values():
            unknown = set(spec.depends_on) - self._specs.keys()
            if unknown:
                raise StageDependencyError(f"阶段 {spec.name!r} 依赖未注册阶段：{sorted(unknown)}")
        temporary: set[str] = set()
        permanent: set[str] = set()
        order: list[str] = []
        def visit(name: str) -> None:
            if name in permanent:
                return
            if name in temporary:
                raise StageDependencyError(f"Stage DAG 存在循环依赖，涉及阶段：{name}")
            temporary.add(name)
            for dependency in self._specs[name].depends_on:
                visit(dependency)
            temporary.remove(name)
            permanent.add(name)
            order.append(name)
        for name in self._specs:
            visit(name)
        return tuple(order)

    def _stage_fingerprint(self, spec: StageSpec, context: StageContext) -> str:
        if spec.fingerprint is not None:
            value = spec.fingerprint(context)
            if not isinstance(value, str) or not value:
                raise ValueError(f"Stage {spec.name!r} 的 fingerprint 函数必须返回非空字符串。")
            return value
        dependency_results = {dep: context.state.get(dep) for dep in spec.depends_on}
        return canonical_fingerprint({
            "stage": spec.name,
            "metadata": dict(spec.metadata),
            "dependencies": dependency_results,
        })

    def _record_cached_stage(self, name: str, checkpoint_status: str) -> str:
        now = datetime.now(timezone.utc).isoformat()
        stage_id = uuid.uuid4().hex
        record = {
            "stage_id": stage_id, "name": name, "status": "SKIPPED",
            "started_at": now, "finished_at": now, "duration_seconds": 0.0,
            "detail": "命中有效 Checkpoint，复用此前结果。", "error": None,
            "metadata": {"cache_hit": True, "checkpoint_status": checkpoint_status},
            "status_history": [{"from_status": "PENDING", "to_status": "SKIPPED",
                                "timestamp": now, "reason": "checkpoint_hit"}],
        }
        self.records.append(record)
        self._notify()
        return stage_id

    def execute_all(
        self, context: StageContext | None = None, *, stop_on_failure: bool = True,
        checkpoint_store: CheckpointStore | None = None, resume: bool = True,
    ) -> dict[str, StageOutcome]:
        """Execute the DAG, optionally reusing matching durable checkpoints.

        Fingerprints include stage metadata and JSON-compatible dependency results.
        Supply StageSpec.fingerprint when inputs include files, DataFrames, database
        snapshots, or other values that cannot be represented deterministically as JSON.
        """
        if self._execution_started:
            raise StageOrchestrationError(
                "同一个 StageOrchestrator 实例只能执行一次 execute_all；"
                "请为新的执行轮次创建新实例。"
            )
        self._execution_started = True
        context = context or StageContext(run_id=self.run_id)
        if checkpoint_store is not None and context.run_id not in (None, checkpoint_store.run_id):
            raise ValueError("StageContext.run_id 与 CheckpointStore.run_id 不一致。")
        halted = False
        for name in self.validate_plan():
            spec = self._specs[name]
            if halted:
                self.skip_stage(name, reason="前序阶段失败，stop_on_failure=True")
                self._outcomes[name] = StageOutcome(name, "SKIPPED")
                continue
            failed_dependencies = [dep for dep in spec.depends_on
                                   if dep not in self._outcomes or not self._outcomes[dep].successful]
            if failed_dependencies:
                self.skip_stage(name, reason=f"依赖阶段未成功：{', '.join(failed_dependencies)}")
                self._outcomes[name] = StageOutcome(name, "SKIPPED")
                continue

            fingerprint = self._stage_fingerprint(spec, context) if checkpoint_store is not None else None
            lock_context = nullcontext()
            if self.lock_manager is not None:
                resources = [f"stage:{context.run_id or self.run_id or 'default'}:{name}", *spec.resources]
                lock_context = self.lock_manager.acquire_many(resources)

            with lock_context:
                # Re-check only after acquiring the stage lock. This closes the
                # check-then-act race between independent processes.
                checkpoint = checkpoint_store.get(name, fingerprint) if checkpoint_store is not None and resume else None
                if checkpoint is not None:
                    stage_id = self._record_cached_stage(name, checkpoint.status)
                    context.state[name] = checkpoint.result
                    final_outcome = StageOutcome(
                        name, checkpoint.status, result=checkpoint.result,
                        stage_id=stage_id, cached=True,
                    )
                else:
                    policy = spec.retry_policy
                    attempt = 0
                    final_outcome = None
                    while True:
                        attempt += 1
                        stage_metadata = {**dict(spec.metadata), "attempt": attempt,
                                          "max_attempts": policy.max_retries + 1}
                        token = self.start_stage(name, metadata=stage_metadata,
                                                 detail=f"执行尝试 {attempt}/{policy.max_retries + 1}")
                        try:
                            result = spec.action(context)
                        except Exception as exc:
                            # Only business-action failures are eligible for retry.
                            self.fail_stage(token, exc)
                            if policy.allows(exc, attempt):
                                delay = policy.delay_for(attempt)
                                if delay:
                                    time.sleep(delay)
                                continue
                            final_outcome = StageOutcome(
                                name, "FAILED", error=f"{type(exc).__name__}: {exc}",
                                stage_id=token.stage_id,
                            )
                            break

                        # The business action has completed. A checkpoint write
                        # failure must never re-enter the action retry loop: doing
                        # so could repeat irreversible external side effects.
                        if checkpoint_store is not None:
                            try:
                                checkpoint_store.save(
                                    name, fingerprint, result, status="SUCCESS",
                                    metadata={"stage_id": token.stage_id, "attempt": attempt,
                                              "fingerprint": fingerprint},
                                )
                            except Exception as exc:
                                checkpoint_error = CheckpointPersistenceError(
                                    "业务操作已成功，但 Checkpoint 持久化失败；"
                                    "为避免重复副作用，本阶段不会自动重试。"
                                    f" 原始错误：{type(exc).__name__}: {exc}"
                                )
                                self.finish_stage(
                                    token, "WARNING",
                                    detail="业务操作成功，但恢复检查点未能持久化。",
                                    error=checkpoint_error,
                                )
                                final_outcome = StageOutcome(
                                    name, "WARNING", result=result,
                                    error=str(checkpoint_error),
                                    stage_id=token.stage_id,
                                )
                                context.state[name] = result
                                break

                        self.finish_stage(token, "SUCCESS", detail=f"执行尝试 {attempt} 成功")
                        final_outcome = StageOutcome(name, "SUCCESS", result=result,
                                                     stage_id=token.stage_id)
                        context.state[name] = result
                        break
            assert final_outcome is not None
            self._outcomes[name] = final_outcome
            if not final_outcome.successful and stop_on_failure:
                halted = True
        return dict(self._outcomes)

    def inspect_recovery(self, previous_records: Iterable[Mapping[str, Any]], *,
                         checkpoint_store: CheckpointStore | None = None,
                         retry_failed: bool = True) -> RecoveryReport:
        """Build a recovery report from prior persisted stage records."""
        if checkpoint_store is not None and self.run_id not in (None, checkpoint_store.run_id):
            raise ValueError("StageOrchestrator.run_id 与 CheckpointStore.run_id 不一致。")
        checkpoint_fingerprints = (
            {item["name"]: item["fingerprint"] for item in checkpoint_store.list()}
            if checkpoint_store else {}
        )
        manager = RecoveryManager(self.run_id or (checkpoint_store.run_id if checkpoint_store else "recovery"))
        return manager.inspect(
            previous_records,
            checkpoint_fingerprints=checkpoint_fingerprints,
            retry_failed=retry_failed,
        )

    def reconcile_interrupted(self, previous_records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Close stale RUNNING records from a prior process as INTERRUPTED."""
        manager = RecoveryManager(self.run_id or "recovery")
        return manager.reconcile(previous_records)

    def get_outcomes(self) -> dict[str, StageOutcome]:
        return dict(self._outcomes)

    def get_records(self) -> list[dict[str, Any]]:
        return [dict(record) for record in self.records]
