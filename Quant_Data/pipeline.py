
"""AShare_Quant - Daily Data Pipeline

流程：
Universe -> Trading Calendar -> Coverage Audit -> Collector -> Staging
-> Validator 1 -> Cleaner -> Validator 2 -> Qlib Converter

原始行情文件只读，Cleaner 输出写入隔离的临时目录。
"""

from __future__ import annotations

import argparse
import contextvars
from contextlib import nullcontext
import tempfile
import time
import traceback
import uuid

from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import cleaner
import collector
import config
import pipeline_registry as registry
import run_registry as run_record_registry
import qlib_converter
import universe
import validator
from providers.models import normalize_adjustment
from execution.orchestrator import StageOrchestrator
from execution.checkpoints import CheckpointStore, canonical_fingerprint
from execution.recovery import RecoveryManager
from execution.locks import ResourceLockManager


ADJUST_TO_LAYER = {
    "": "Raw",
    "qfq": "QFQ",
    "hfq": "HFQ"
}

ADJUST_TO_QLIB = {
    "": "bfq",
    "qfq": "qfq",
    "hfq": "hfq"
}


# ============================================================
# 1. Pipeline 进度工具
# ============================================================

@dataclass
class _StageToken:
    name: str
    started_perf: float
    started_at: str
    stage_id: str


_RUN_CONTEXT = contextvars.ContextVar("quant_data_pipeline_run", default=None)


def _execution_lock_manager() -> ResourceLockManager:
    root = Path(config.PROJECT_ROOT).expanduser().resolve()
    return ResourceLockManager(root / ".execution_locks", timeout=120.0)


def _resource_lock(resource: str):
    context = _RUN_CONTEXT.get() or {}
    manager = context.get("lock_manager")
    return manager.lock(resource) if manager is not None else nullcontext()


def _market_source_descriptor() -> dict:
    """Return the same active source profile used by Provider Factory."""
    from source_management import DataSourceManager

    store_path = Path(config.PROJECT_ROOT).expanduser().resolve() / "Config" / "data_sources.json"
    manager = DataSourceManager(
        store_path=store_path,
        settings=config.SETTINGS,
        bootstrap=True,
    )
    source = manager.get_default_source("market")
    return {"provider": source["provider"], "options": dict(source.get("options") or {})}


def recover_pipeline_run(
    run_id: str,
    *,
    run_dir: str | Path | None = None,
    expected_fingerprints: dict[str, str] | None = None,
) -> tuple[dict, object]:
    """Reconcile an abandoned Run after its execution lease is confirmed free.

    This repairs persisted RUNNING Stage records and writes a recovery report.
    It does not blindly resume side-effecting stages; callers must review the
    report and rerun only operations whose output/idempotency boundary is known.
    """
    root = Path(config.PROJECT_ROOT).expanduser().resolve()
    resolved_run_dir = Path(run_dir).expanduser().resolve() if run_dir else run_record_registry.get_default_run_dir()
    lock_manager = ResourceLockManager(root / ".execution_locks", timeout=0.0)
    record = run_record_registry.load_run(run_id, run_dir=resolved_run_dir)
    if record is None:
        raise ValueError(f"Run 不存在：{run_id}")
    # Acquire the same request lock as run_pipeline before checking the Run
    # lease. This closes the create_run -> lease-acquire race window.
    request_fingerprint = canonical_fingerprint(record.get("request", {}))
    checkpoint_store = CheckpointStore(run_id, root / "pipeline_checkpoints")
    recovery = RecoveryManager(run_id, journal_directory=root / "recovery_reports")
    with lock_manager.lock(f"pipeline-request:{request_fingerprint}"):
        return recovery.reconcile_run(
            run_record_registry,
            run_dir=resolved_run_dir,
            execution_lock_path=lock_manager.lock_path(f"run-lease:{run_id}"),
            checkpoint_store=checkpoint_store,
            expected_fingerprints=expected_fingerprints,
        )


def _persist_stages(context) -> None:
    """将当前阶段列表写回 Registry；观测失败不改变 Pipeline 主流程。"""
    if not context or not context.get("run_id"):
        return
    try:
        run_record_registry.update_run(
            context["run_id"],
            {"stages": context["stages"]},
            run_dir=context.get("run_dir"),
        )
    except Exception as exc:
        print(f"[Observability] 阶段记录写入失败：{exc}", flush=True)


def _finish_stage(token, status, detail="", error=None):
    context = _RUN_CONTEXT.get()
    if isinstance(token, (int, float)):
        return max(0.0, time.perf_counter() - token)
    if context and context.get("orchestrator"):
        elapsed = context["orchestrator"].finish_stage(
            token, status, detail=detail, error=error
        )
        if context.get("active_stage") is token:
            context["active_stage"] = None
        return elapsed
    # Backward-compatible fallback for direct helper calls outside run_pipeline.
    return max(0.0, time.perf_counter() - token.started_perf)


def stage_start(name):
    print("\n" + "=" * 68, flush=True)
    print(f"[Pipeline] 开始：{name}", flush=True)
    print("=" * 68, flush=True)
    context = _RUN_CONTEXT.get()
    if context and context.get("orchestrator"):
        token = context["orchestrator"].start_stage(name)
        context["active_stage"] = token
        return token
    started = time.perf_counter()
    return _StageToken(
        name=name,
        started_perf=started,
        started_at=datetime.now(timezone.utc).isoformat(),
        stage_id=uuid.uuid4().hex,
    )


def stage_done(name, started, detail=""):
    elapsed = _finish_stage(started, "SUCCESS", detail=detail)
    print(
        f"[Pipeline] 完成：{name} | "
        f"耗时：{elapsed:.2f}s | {detail}",
        flush=True
    )


def stage_failed(name, started, error):
    elapsed = _finish_stage(started, "FAILED", error=error)
    print(
        f"[Pipeline] 失败：{name} | "
        f"耗时：{elapsed:.2f}s | 原因：{error}",
        flush=True
    )


def _request_record_summary(request, allow_collect):
    """构造可 JSON 序列化的请求摘要。"""
    symbols = _pool_symbols(request.stocks)
    summary = {
        "stock_count": len(symbols),
        "symbols": symbols,
        "start_date": request.start_date.isoformat(),
        "end_date": request.end_date.isoformat(),
        "adjust": request.adjust or "bfq",
        "frequency": request.frequency,
        "gap_policy": request.gap_policy,
        "excluded_symbols": list(request.excluded_symbols),
        "allow_collect": bool(allow_collect),
    }
    for field in ("truncated_from_start", "truncated_from_end"):
        value = getattr(request, field, None)
        summary[field] = value.isoformat() if value else None
    summary["truncation_calendar_source"] = request.truncation_calendar_source
    summary["truncation_sessions"] = request.truncation_sessions
    return summary


def _result_record_summary(value):
    """将 Pipeline 返回对象压缩为 JSON-safe 摘要，避免写入 DataFrame。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _result_record_summary(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_result_record_summary(v) for v in value]
    if isinstance(value, pd.DataFrame):
        return {"row_count": int(len(value)), "columns": [str(c) for c in value.columns]}
    if hasattr(value, "__dict__"):
        return _result_record_summary(vars(value))
    return str(value)


def print_validation_issues(issues, title):
    print(f"\n========== {title} ==========")

    if issues.empty:
        print("没有发现问题。")
        return

    summary = (
        issues.groupby(["severity", "category"])["count"]
        .sum()
        .reset_index()
    )

    print(summary.to_string(index=False))

    blocking = issues[
        issues["severity"].isin(["error", "critical"])
    ]

    if not blocking.empty:
        print("\n需要关注的证券：")

        print(
            blocking[
                ["symbol", "category", "severity", "count"]
            ].to_string(index=False)
        )


def _blocking(issues: pd.DataFrame) -> bool:
    """判断是否存在阻断性问题。"""

    if issues.empty:
        return False

    return issues["severity"].isin(
        ["error", "critical"]
    ).any()


# ============================================================
# 2. 请求数据结构
# ============================================================

@dataclass(frozen=True)
class PipelineRequest:
    stocks: list[dict]
    start_date: date
    end_date: date
    adjust: str
    frequency: str = "day"

    gap_policy: str = "per_security_history"
    excluded_symbols: tuple[str, ...] = ()

    truncated_from_start: date | None = None
    truncated_from_end: date | None = None

    truncation_calendar_source: str | None = None
    truncation_sessions: int | None = None


def _parse_date(value: str) -> date:
    return pd.to_datetime(value, errors="raise").date()


def _raw_dir(adjust: str) -> Path:
    return Path(config.get_adjustment_paths(adjust)[0])


# ============================================================
# 新增：Qlib 参数导出辅助函数
# ============================================================

def _export_qlib_config(
    request,
    provider_dir: Path,
    layer: str
) -> dict:
    """
    导出 Qlib 数据参数。

    导出失败只记录错误，不改变原 Pipeline 的数据处理结果。
    """

    started = stage_start("Qlib 数据参数导出")

    try:
        # 延迟导入，避免导出模块问题影响原有数据处理流程。
        import qlib_config_exporter

        with _resource_lock("qlib-config-export"):
            qlib_config_exporter.export_qlib_config(
                request=request,
                provider_dir=provider_dir,
                layer=layer,
                benchmark_code="SH000300",
            )

        stage_done(
            "Qlib 数据参数导出",
            started,
            "配置文件已生成"
        )

        return {
            "status": "SUCCESS",
            "output_dir": (
                Path(__file__).resolve().parent
                / "Qlib_Data_Info"
            ),
        }

    except Exception as exc:
        stage_failed(
            "Qlib 数据参数导出",
            started,
            exc
        )

        return {
            "status": "FAILED",
            "error": str(exc),
        }


def _pool_symbols(stocks: list[dict]) -> list[str]:
    return sorted({
        universe.normalize_symbol(item["symbol"])
        for item in stocks
        if universe.normalize_symbol(item["symbol"])
    })


def _ensure_trading_calendar(request: PipelineRequest) -> dict:
    """根据本次 Pipeline 研究区间补齐并验证交易日历。"""

    started = stage_start("交易日历检查与补齐")

    try:
        import trading_calendar_collector

        result = trading_calendar_collector.collect_trading_calendar(
            start_date=request.start_date,
            end_date=request.end_date
        )

        if not result.get("complete", False):
            raise RuntimeError(
                "交易日历未通过完整性验证，停止 Pipeline。"
                f"验证结果：{result}"
            )

        stage_done(
            "交易日历检查与补齐",
            started,
            f"数据库日期：{result['database_count']} | "
            f"基准日期：{result['expected_count']} | "
            f"缺失：{result['missing_count']}"
        )

        return result

    except Exception as exc:
        stage_failed("交易日历检查与补齐", started, exc)
        raise


# ============================================================
# 3. 股票池排除
# ============================================================

def exclude_unavailable_stocks(
    request: PipelineRequest,
    coverage: dict
) -> PipelineRequest:

    excluded = sorted({
        task["symbol"]
        for task in coverage.get("repair_tasks", [])
    })

    if not excluded:
        raise ValueError("没有可排除的不可补齐证券。")

    retained = [
        stock for stock in request.stocks
        if universe.normalize_symbol(
            stock.get("symbol")
        ) not in excluded
    ]

    if not retained:
        raise ValueError("排除后股票池为空。")

    return PipelineRequest(
        stocks=retained,
        start_date=request.start_date,
        end_date=request.end_date,
        adjust=request.adjust,
        frequency=request.frequency,
        gap_policy="exclude_unavailable",
        excluded_symbols=tuple(
            sorted(set(request.excluded_symbols) | set(excluded))
        ),
        truncated_from_start=request.truncated_from_start,
        truncated_from_end=request.truncated_from_end,
        truncation_calendar_source=request.truncation_calendar_source,
        truncation_sessions=request.truncation_sessions
    )


# ============================================================
# 4. 有效交易区间
# ============================================================

def _active_intervals(
    stock: dict,
    request: PipelineRequest,
    metadata: pd.DataFrame
):
    symbol = universe.normalize_symbol(
        stock.get("symbol")
    )

    start = pd.Timestamp(request.start_date)
    end = pd.Timestamp(request.end_date)

    if not metadata.empty:
        record = metadata[
            metadata["symbol"] == symbol
        ]

        if not record.empty:
            listed = pd.to_datetime(
                record.iloc[-1].get("list_date"),
                errors="coerce"
            )

            delisted = pd.to_datetime(
                record.iloc[-1].get("delist_date"),
                errors="coerce"
            )

            if pd.notna(listed):
                start = max(start, listed.normalize())

            if pd.notna(delisted):
                end = min(end, delisted.normalize())

    scopes = stock.get("membership_intervals") or [
        {
            "start_date": start,
            "end_date": end
        }
    ]

    intervals = []

    for scope in scopes:
        scope_start = pd.to_datetime(
            scope.get("start_date"),
            errors="coerce"
        )

        scope_end = pd.to_datetime(
            scope.get("end_date"),
            errors="coerce"
        )

        left = (
            max(start, scope_start.normalize())
            if pd.notna(scope_start)
            else start
        )

        right = (
            min(end, scope_end.normalize())
            if pd.notna(scope_end)
            else end
        )

        if left <= right:
            intervals.append((left, right))

    return intervals


# ============================================================
# 5. 数据覆盖审计
# ============================================================

def inspect_parquet(request: PipelineRequest) -> dict:
    """只读审计指定股票池及复权层的数据覆盖情况。"""

    started = time.perf_counter()

    expected = _pool_symbols(request.stocks)
    directory = _raw_dir(request.adjust)

    metadata = validator.load_stock_metadata()

    metadata_available = (
        not metadata.empty
        and metadata[
            ["list_date", "delist_date"]
        ].notna().any().any()
    )

    observed_by_symbol = {}
    unreadable = []
    layer_errors = []

    total = len(expected)

    print(
        f"\n[Coverage] 开始检查 {total} 只股票",
        flush=True
    )

    for index, symbol in enumerate(expected, 1):

        path = directory / f"{symbol}.parquet"

        if path.exists():

            try:
                frame = pd.read_parquet(path)

                if "trade_date" not in frame:
                    layer_errors.append({
                        "symbol": symbol,
                        "category": "missing_trade_date",
                        "detail": str(path)
                    })

                else:
                    if "adjust" in frame:
                        labels = set(
                            frame["adjust"]
                            .dropna()
                            .astype(str)
                        )

                        canonical_labels = {
                            normalize_adjustment(value) for value in labels
                        }
                        expected_adjustment = normalize_adjustment(request.adjust)
                        if canonical_labels and canonical_labels != {expected_adjustment}:
                            layer_errors.append({
                                "symbol": symbol,
                                "category": "adjustment_layer_mismatch",
                                "detail": (
                                    f"expected {expected_adjustment!r}"
                                )
                            })
                        else:
                            observed_by_symbol[symbol] = set(
                                pd.to_datetime(
                                    frame["trade_date"],
                                    errors="coerce"
                                ).dropna().dt.normalize()
                            )

                    else:
                        observed_by_symbol[symbol] = set(
                            pd.to_datetime(
                                frame["trade_date"],
                                errors="coerce"
                            ).dropna().dt.normalize()
                        )

            except Exception as exc:
                unreadable.append({
                    "symbol": symbol,
                    "category": "unreadable_file",
                    "detail": str(exc)
                })

        if index % 10 == 0 or index == total:
            print(
                f"[Coverage] {index}/{total} | "
                f"已读取：{len(observed_by_symbol)} | "
                f"不可读取：{len(unreadable)} | "
                f"复权层错误：{len(layer_errors)}",
                flush=True
            )

    all_observed = (
        set().union(*observed_by_symbol.values())
        if observed_by_symbol
        else set()
    )

    calendar, calendar_source = validator.load_trading_calendar(
        request.start_date,
        request.end_date,
        fallback_dates=all_observed
    )

    rows = []
    repair_tasks = []
    warnings = []
    missing = []
    incomplete = []
    out_of_scope = []

    stock_map = {
        universe.normalize_symbol(s["symbol"]): s
        for s in request.stocks
        if universe.normalize_symbol(s.get("symbol"))
    }

    for index, symbol in enumerate(expected, 1):

        intervals = _active_intervals(
            stock_map[symbol],
            request,
            metadata
        )

        expected_dates = {
            d
            for start, end in intervals
            for d in calendar
            if start <= d <= end
        }

        observed = observed_by_symbol.get(
            symbol, set()
        )

        absent = sorted(
            expected_dates - observed
        )

        row = {
            "dataset": ADJUST_TO_LAYER[request.adjust],
            "adjust": request.adjust,
            "symbol": symbol,

            "intervals": [
                {
                    "start_date": a.date().isoformat(),
                    "end_date": b.date().isoformat()
                }
                for a, b in intervals
            ],

            "expected_trading_days": len(expected_dates),

            "observed_trading_days": len(
                observed & expected_dates
            ),

            "missing_trading_days": [
                d.date().isoformat()
                for d in absent
            ],

            "calendar_source": calendar_source
        }

        rows.append(row)

        if not intervals:
            out_of_scope.append({
                "symbol": symbol,
                "category": "no_active_research_interval",
                "detail": "上市/退市或股票池有效区间与研究区间无交集。",
                "source_file_exists": (
                    directory / f"{symbol}.parquet"
                ).exists()
            })

            continue

        if symbol not in observed_by_symbol:

            missing.append(symbol)

            repair_tasks.append({
                "symbol": symbol,
                "reason": "missing_file",
                "intervals": row["intervals"],
                "adjust": request.adjust
            })

        elif absent:

            incomplete.append(symbol)

            # 关键区分：
            # 若文件存在，但其日期与本次有效研究区间完全没有交集，
            # 这不是普通的零星交易日缺口（可能包含停牌日），而是当前
            # 研究区间没有任何可用行情。此时应生成完整有效区间的补采任务。
            # 若已有部分区间数据，则仍不自动补采 absent 日期，因为缺口
            # 可能由停牌造成；继续保留原有 warning 语义。
            has_in_scope_data = bool(observed & expected_dates)

            if not has_in_scope_data:
                repair_tasks.append({
                    "symbol": symbol,
                    "reason": "no_research_overlap",
                    "intervals": row["intervals"],
                    "adjust": request.adjust
                })
            else:
                category = (
                    "unverified_trading_gap"
                    if calendar_source not in {
                        "trading_calendar",
                        "index_daily"
                    }
                    else "suspension_or_market_data_gap"
                )

                warnings.append({
                    "symbol": symbol,
                    "category": category,
                    "dates": row["missing_trading_days"],
                    "detail": "缺少停牌日历或停牌标记；不自动采集。"
                })

        if index % 20 == 0 or index == total:
            print(
                f"[Coverage] 日期审计：{index}/{total}",
                flush=True
            )

    if not metadata_available:
        warnings.append({
            "symbol": "",
            "category": "lifecycle_metadata_unavailable",
            "dates": [],
            "detail": "上市/退市日期缺失。"
        })

    if calendar_source == "unavailable":
        warnings.append({
            "symbol": "",
            "category": "trading_calendar_unavailable",
            "dates": [],
            "detail": "未找到可用交易日历。"
        })

    status = (
        "BLOCKED"
        if unreadable or layer_errors
        else "COLLECTION_REQUIRED"
        if repair_tasks
        else "WARNING"
        if warnings
        else "PASS"
    )

    elapsed = time.perf_counter() - started

    print(
        f"\n[Coverage] 完成：{status} | "
        f"缺失文件 {len(missing)} | "
        f"不完整证券 {len(incomplete)} | "
        f"耗时 {elapsed:.2f}s",
        flush=True
    )

    return {
        "directory": directory,
        "adjust": request.adjust,
        "calendar_source": calendar_source,
        "status": status,
        "missing": missing,
        "incomplete": incomplete,
        "unreadable": unreadable,
        "layer_errors": layer_errors,
        "warnings": warnings,
        "coverage_rows": rows,
        "repair_tasks": repair_tasks,
        "out_of_scope": out_of_scope
    }


# ============================================================
# 6. 数据暂存
# ============================================================

def _stage_requested_parquet(
    request: PipelineRequest,
    destination: Path
) -> Path:

    started = time.perf_counter()

    destination.mkdir(
        parents=True,
        exist_ok=True
    )

    metadata = validator.load_stock_metadata()

    stocks_by_symbol = {
        universe.normalize_symbol(item["symbol"]): item
        for item in request.stocks
    }

    symbols = _pool_symbols(request.stocks)

    staged = 0
    skipped = 0
    total = len(symbols)

    print(
        f"\n[Staging] 开始暂存 {total} 只股票",
        flush=True
    )

    for index, symbol in enumerate(symbols, 1):

        intervals = _active_intervals(
            stocks_by_symbol[symbol],
            request,
            metadata
        )

        if not intervals:
            skipped += 1
            continue

        source = (
            _raw_dir(request.adjust)
            / f"{symbol}.parquet"
        )

        frame = pd.read_parquet(source)

        dates = pd.to_datetime(
            frame["trade_date"],
            errors="coerce"
        )

        active = pd.Series(
            False,
            index=frame.index
        )

        for left, right in intervals:
            active |= dates.between(left, right)

        selected = frame.loc[
            (dates.dt.date >= request.start_date)
            & (dates.dt.date <= request.end_date)
            & active
        ].copy()

        if selected.empty:
            skipped += 1

        else:
            temporary = (
                destination / f".{symbol}.tmp.parquet"
            )

            selected.to_parquet(
                temporary,
                index=False,
                compression="snappy"
            )

            temporary.replace(
                destination / f"{symbol}.parquet"
            )

            staged += 1

        if index % 10 == 0 or index == total:
            print(
                f"[Staging] {index}/{total} | "
                f"暂存 {staged} | 跳过 {skipped}",
                flush=True
            )

    stage_done(
        "Parquet 数据暂存",
        started,
        f"成功 {staged} | 跳过 {skipped}"
    )

    return destination


# ============================================================
# 7. Manifest
# ============================================================

def _expected_manifest(
    request: PipelineRequest,
    raw_files: list[Path],
    coverage: dict | None = None
) -> dict:

    return {
        "pool_fingerprint": registry.stock_fingerprint(
            _pool_symbols(request.stocks)
        ),

        "start_date": request.start_date.isoformat(),
        "end_date": request.end_date.isoformat(),

        "adjust": request.adjust,
        "frequency": request.frequency,

        "gap_policy": request.gap_policy,
        "excluded_symbols": list(request.excluded_symbols),

        "out_of_scope": (
            coverage or {}
        ).get("out_of_scope", []),

        "truncation": {
            "from_start_date": (
                request.truncated_from_start
                or request.start_date
            ).isoformat(),

            "from_end_date": (
                request.truncated_from_end
                or request.end_date
            ).isoformat(),

            "calendar_source": request.truncation_calendar_source,
            "sessions": request.truncation_sessions
        },

        "validation_version": qlib_converter.MARKET_VALIDATION_VERSION,
        "source_fingerprint": registry.source_fingerprint(
            raw_files
        )
    }



def _register_qlib_lineage(
    *,
    request: PipelineRequest,
    provider_dir: Path,
    expected_manifest: dict,
    output_role: str,
) -> dict:
    """Register the Qlib dataset and its source-version lineage before Run completion."""
    context = _RUN_CONTEXT.get() or {}
    run_id = context.get("run_id")
    if not run_id:
        # Run Registry 是可选观测设施：其创建失败不能阻断核心数据流水线。
        # 没有有效 run_id 时无法建立合法 RunAssociation/Lineage，明确跳过登记。
        message = "缺少有效 run_id，跳过 Qlib Artifact 与数据血缘登记。"
        print(f"[Artifact Lineage] {message}", flush=True)
        return {
            "status": "SKIPPED",
            "reason": "run_record_unavailable",
            "source_count": 0,
            "lineage_ids": [],
        }

    from artifact_registrar import ArtifactRegistrar

    # 测试与隔离运行会重定向 QLIB_DATA_DIR。项目根目录应随数据根目录一起变化，
    # 不能继续使用 config.PROJECT_ROOT 的正式仓库路径。
    qlib_data_dir = Path(config.QLIB_DATA_DIR).expanduser().resolve()
    if qlib_data_dir.parent.name.lower() == "data":
        project_root = qlib_data_dir.parent.parent
    else:
        project_root = Path(config.PROJECT_ROOT).expanduser().resolve()

    source = _market_source_descriptor()
    registrar = ArtifactRegistrar(project_root=project_root)
    result = registrar.register_qlib_dataset(
        run_id=run_id,
        provider_dir=provider_dir,
        source_dir=_raw_dir(request.adjust),
        adjustment="raw" if request.adjust in ("", "bfq") else request.adjust,
        frequency="1d" if request.frequency in ("day", "daily") else request.frequency,
        pool_fingerprint=expected_manifest["pool_fingerprint"],
        pipeline_parameters=expected_manifest,
        market_provider=source["provider"],
        market_source_api=source["options"].get("api"),
        output_role=output_role,
    )
    print(
        "[Artifact Lineage] Qlib 数据集登记完成 | "
        f"sources={result['source_count']} | "
        f"lineage_edges={len(result['lineage_ids'])} | "
        f"version={result['version_id']}",
        flush=True,
    )
    return result


# ============================================================
# 8. 主 Pipeline
# ============================================================

def _run_pipeline_impl(
    request: PipelineRequest,
    allow_collect: bool = False
) -> dict:

    pipeline_started = time.perf_counter()

    def finish(status, **kwargs):
        elapsed = time.perf_counter() - pipeline_started

        print("\n" + "=" * 68)
        print(f"[Pipeline] 最终状态：{status}")
        print(f"[Pipeline] 总耗时：{elapsed:.2f}s")
        print("=" * 68)

        result = {
            "status": status,
            **kwargs
        }

        context = _RUN_CONTEXT.get()
        if context and context.get("run_id"):
            try:
                run_record_registry.complete_run(
                    context["run_id"],
                    status=status,
                    result=_result_record_summary(result),
                    run_dir=context.get("run_dir"),
                )
                context["completed"] = True
            except Exception as exc:
                print(f"[Observability] Pipeline 完成记录写入失败：{exc}", flush=True)

        return result

    if request.frequency != "day":
        raise ValueError("第一版 Pipeline 仅支持日线。")

    if request.adjust not in ADJUST_TO_LAYER:
        raise ValueError("复权方式仅支持 bfq、qfq、hfq。")

    if request.start_date > request.end_date:
        raise ValueError("开始日期不能晚于结束日期。")

    layer = ADJUST_TO_LAYER[request.adjust]

    print("\n" + "#" * 68)
    print("AShare_Quant Pipeline")
    print("#" * 68)

    print(f"股票数量：{len(request.stocks)}")
    print(f"研究区间：{request.start_date} 至 {request.end_date}")
    print(f"复权方式：{request.adjust or 'bfq'}")
    print(f"数据层：{layer}")
    print(f"频率：{request.frequency}")

    print("#" * 68)

    # --------------------------------------------------------
    # 1. Coverage Audit
    # --------------------------------------------------------

    started = stage_start("数据覆盖审计")

    coverage = inspect_parquet(request)

    stage_done(
        "数据覆盖审计",
        started,
        f"状态：{coverage['status']} | "
        f"缺失：{len(coverage['missing'])} | "
        f"不完整：{len(coverage['incomplete'])}"
    )

    if coverage["status"] == "BLOCKED":
        print("\n不可读取文件：")
        print(coverage["unreadable"])

        print("\n复权层错误：")
        print(coverage["layer_errors"])

        return finish(
            "BLOCKED",
            coverage=coverage,
            message="数据文件不可读或复权层混写。"
        )

    # --------------------------------------------------------
    # 2. Collector
    # --------------------------------------------------------

    collection_outcomes = {}

    if coverage["repair_tasks"]:

        if not allow_collect:
            return finish(
                "COLLECTION_REQUIRED",
                coverage=coverage,
                message="存在缺失文件，但没有获得采集授权。"
            )

        started = stage_start("Collector 定向数据采集")

        tasks = coverage["repair_tasks"]

        by_symbol = {
            universe.normalize_symbol(item["symbol"]): item
            for item in request.stocks
        }

        successful_symbols = set()

        for index, task in enumerate(tasks, 1):

            symbol = task["symbol"]

            print(
                f"\n[Collector 总进度 {index}/{len(tasks)}] "
                f"{symbol}",
                flush=True
            )

            stock = by_symbol[symbol]

            for interval in task["intervals"]:

                # D10.2: the Collector owns the market-data persistence lock.
                # Keeping a Pipeline-side lock here would double-acquire the
                # same non-reentrant resource when Collector enters its storage
                # boundary. Pipeline remains responsible for orchestration only.
                result = collector.collect_stocks(
                    [stock],
                    date.fromisoformat(interval["start_date"]),
                    date.fromisoformat(interval["end_date"]),
                    request.adjust
                )

                interval_outcome = result.get("outcomes", {}).get(
                    symbol,
                    {
                        "status": "FAILED",
                        "message": "Collector 未返回单股结果"
                    }
                )
                previous = collection_outcomes.get(symbol, {})
                if interval_outcome.get("status") == "SUCCESS":
                    successful_symbols.add(symbol)
                # 聚合整只股票的多个缺口区间，避免后一个 SKIPPED/FAILED
                # 覆盖前一个区间已成功写入的最终文件。
                prior_intervals = list(previous.get("interval_outcomes", []))
                if previous and not prior_intervals:
                    prior_intervals.append({
                        key: value for key, value in previous.items()
                        if key != "interval_outcomes"
                    })
                interval_outcomes = prior_intervals + [dict(interval_outcome)]
                statuses = {item.get("status") for item in interval_outcomes}
                if "SUCCESS" in statuses:
                    aggregate_status = "SUCCESS"
                elif "FAILED" in statuses:
                    aggregate_status = "FAILED"
                elif "EMPTY" in statuses:
                    aggregate_status = "EMPTY"
                else:
                    aggregate_status = "SKIPPED"
                collection_outcomes[symbol] = {
                    "status": aggregate_status,
                    "interval_outcomes": interval_outcomes,
                    "message": f"区间结果：{len(interval_outcomes)} 个；状态：{aggregate_status}",
                }

        coverage = inspect_parquet(request)

        # 只登记本次确实成功写入过的证券；每只证券在所有缺口区间
        # 处理结束后登记一次最终文件，而不是按 interval 重复登记。
        if successful_symbols:
            context = _RUN_CONTEXT.get() or {}
            run_id = context.get("run_id")
            if not run_id:
                raise RuntimeError(
                    "本次采集产生了新数据，但 Pipeline Run 未创建成功，"
                    "无法建立 Artifact RunAssociation。"
                )
            from artifact_registrar import ArtifactRegistrar
            registrar = ArtifactRegistrar()
            data_dir = _raw_dir(request.adjust)
            source = _market_source_descriptor()
            registered = registrar.register_many(
                run_id=run_id,
                items=[
                    {
                        "symbol": symbol,
                        "adjustment": "raw" if request.adjust in ("", "bfq") else request.adjust,
                        "file_path": data_dir / f"{symbol}.parquet",
                        "provider": source["provider"],
                        "source_api": source["options"].get("api"),
                        "processing_parameters": {
                            "frequency": "1d",
                            "requested_start_date": request.start_date.isoformat(),
                            "requested_end_date": request.end_date.isoformat(),
                        },
                    }
                    for symbol in sorted(successful_symbols)
                ],
            )
            current_run = run_record_registry.load_run(run_id)
            artifacts = dict((current_run or {}).get("artifacts") or {})
            artifacts["produced"] = registered
            run_record_registry.update_run(
                run_id, {"artifacts": artifacts},
                run_dir=context.get("run_dir"),
            )

        remaining = {
            task["symbol"]
            for task in coverage["repair_tasks"]
        }

        unresolved = [
            {
                "symbol": task["symbol"],
                **collection_outcomes.get(
                    task["symbol"], {}
                )
            }
            for task in tasks
            if (
                task["symbol"] in remaining
                or collection_outcomes.get(
                    task["symbol"], {}
                ).get("status") != "SUCCESS"
            )
        ]

        stage_done(
            "Collector 定向数据采集",
            started,
            f"处理 {len(tasks)} | "
            f"剩余缺口 {len(remaining)}"
        )

        if unresolved:
            return finish(
                "COLLECTION_UNAVAILABLE",
                coverage=coverage,
                collection_outcomes=collection_outcomes,
                unresolved=unresolved,
                message="部分证券未能成功补齐。"
            )

        if coverage["status"] == "BLOCKED":
            return finish(
                "BLOCKED",
                coverage=coverage,
                message="采集后发现文件损坏或复权层混写。"
            )

    else:
        print(
            "\n[Collector] 跳过："
            "当前股票池没有需要补齐的缺失文件。",
            flush=True
        )

    # --------------------------------------------------------
    # 3. Manifest 和缓存检查
    # --------------------------------------------------------

    source_dir = _raw_dir(request.adjust)

    raw_files = sorted(
        source_dir.glob("*.parquet")
    )

    expected = _expected_manifest(
        request,
        raw_files,
        coverage
    )

    provider_dir = (
        Path(config.QLIB_DATA_DIR)
        / "pipeline"
        / ADJUST_TO_QLIB[request.adjust]
        / expected["pool_fingerprint"]
    )

    reusable, reasons = registry.can_reuse(
        provider_dir,
        expected
    )
    print("\n[DEBUG] Pipeline Cache Check")
    print("Provider:", provider_dir)
    print("Reusable:", reusable)
    print("Mismatch Reasons:", reasons)
    if reusable:

        artifact_lineage = _register_qlib_lineage(
            request=request,
            provider_dir=provider_dir,
            expected_manifest=expected,
            output_role="reused",
        )

        # 新增：缓存命中时也生成 Qlib 参数文件
        qlib_config_export = _export_qlib_config(
            request=request,
            provider_dir=provider_dir,
            layer=layer,
        )

        return finish(
            "reused",
            provider_dir=provider_dir,
            coverage=coverage,
            qlib_config_export=qlib_config_export,
            artifact_lineage=artifact_lineage
        )

    reports_root = (
        Path(config.REPORT_DIR)
        / "pipeline"
        / expected["pool_fingerprint"]
    )

    # --------------------------------------------------------
    # 4. Staging
    # --------------------------------------------------------

    with tempfile.TemporaryDirectory(
        prefix="ashare-pipeline-"
    ) as temporary:

        stage = Path(temporary)

        started = stage_start("Parquet 数据暂存")

        staged_source = _stage_requested_parquet(
            request,
            stage / "source"
        )

        staged_files = sorted(
            staged_source.glob("*.parquet")
        )

        if not staged_files:
            _finish_stage(
                started,
                "WARNING",
                detail="暂存目录没有可用的 Parquet 文件；Pipeline 将以 STAGING_EMPTY 结束。",
            )
            return finish(
                "STAGING_EMPTY",
                coverage=coverage,
                message="暂存目录没有可用的 Parquet 文件。"
            )

        stage_done(
            "Parquet 数据暂存",
            started,
            f"文件数量：{len(staged_files)}"
        )

        # ----------------------------------------------------
        # 5. Validator 第一轮
        # ----------------------------------------------------

        started = stage_start("Validator 第一轮验证")

        summary, first_coverage, first_issues = (
            validator.run_audit(
                data_dirs={layer: staged_source}
            )
        )

        first_report_dir = reports_root / "first"

        with _resource_lock(f"pipeline-reports:{first_report_dir.resolve()}"):
            validator.write_reports(
                summary,
                first_coverage,
                first_issues,
                first_report_dir
            )

        print_validation_issues(
            first_issues,
            "第一轮验证结果"
        )

        stage_done(
            "Validator 第一轮验证",
            started,
            f"问题记录：{len(first_issues)}"
        )

        # 结构性问题不能交给 Cleaner 掩盖
        structural_categories = {
            "unreadable_file",
            "missing_columns",
            "file_symbol_mismatch"
        }

        structural = first_issues[
            first_issues["category"].isin(
                structural_categories
            )
        ] if not first_issues.empty else pd.DataFrame()

        if not structural.empty:
            return finish(
                "BLOCKED_FIRST_VALIDATION",
                issues=first_issues,
                coverage=coverage,
                message="发现结构性错误，停止 Cleaner 和转换。"
            )

        # ----------------------------------------------------
        # 6. Cleaner
        # ----------------------------------------------------

        clean_root = stage / "clean"
        quarantine_root = stage / "quarantine"

        cleaned_dir = clean_root / staged_source.name

        started = stage_start("Cleaner 数据清洗")

        with _resource_lock(f"pipeline-reports:{(reports_root / 'cleaner').resolve()}"):
            cleaner_summary, cleaner_issues = cleaner.run_cleaner(
                layers=[layer],
                data_dirs={layer: staged_source},
                clean_root=clean_root,
                quarantine_root=quarantine_root,
                report_dir=reports_root / "cleaner",
                validator_report=(
                    first_report_dir / "validator_issues.csv"
                )
            )

        cleaned_files = (
            sorted(cleaned_dir.glob("*.parquet"))
            if cleaned_dir.exists()
            else []
        )

        cleaned_count = (
            int(cleaner_summary["cleaned_files"].sum())
            if not cleaner_summary.empty
            and "cleaned_files" in cleaner_summary
            else 0
        )

        stage_done(
            "Cleaner 数据清洗",
            started,
            f"清洗文件：{cleaned_count} | "
            f"问题记录：{len(cleaner_issues)}"
        )

        if not cleaned_files:
            return finish(
                "CLEANING_EMPTY",
                coverage=coverage,
                cleaner_issues=cleaner_issues,
                message="Cleaner 没有留下可用文件。"
            )

        # ----------------------------------------------------
        # 7. Validator 第二轮
        # ----------------------------------------------------

        started = stage_start("Validator 第二轮验证")

        second_summary, second_coverage, second_issues = (
            validator.run_audit(
                data_dirs={layer: cleaned_dir}
            )
        )

        with _resource_lock(f"pipeline-reports:{(reports_root / 'second').resolve()}"):
            validator.write_reports(
                second_summary,
                second_coverage,
                second_issues,
                reports_root / "second"
            )

        print_validation_issues(
            second_issues,
            "第二轮验证结果"
        )

        stage_done(
            "Validator 第二轮验证",
            started,
            f"问题记录：{len(second_issues)}"
        )

        if _blocking(second_issues):
            return finish(
                "BLOCKED_SECOND_VALIDATION",
                issues=second_issues,
                coverage=coverage,
                cleaner_issues=cleaner_issues,
                reuse_mismatch=reasons,
                message="清洗后仍存在阻断性错误。"
            )

        # ----------------------------------------------------
        # 8. Qlib Converter
        # ----------------------------------------------------

        started = stage_start("Qlib 数据转换")

        # Provider directory is shared by requests with the same stock-pool
        # fingerprint. Re-check the cache only after acquiring its resource lock
        # so different date windows cannot race while replacing the same output.
        with _resource_lock(f"qlib-provider:{provider_dir.resolve()}"):
            reusable_after_lock, _ = registry.can_reuse(provider_dir, expected)
            if reusable_after_lock:
                from types import SimpleNamespace
                result = SimpleNamespace(files=0, status="skipped")
            else:
                result = qlib_converter.convert_source(
                    cleaned_dir,
                    provider_dir,
                    ADJUST_TO_QLIB[request.adjust]
                )
                registry.write_manifest(
                    provider_dir,
                    {
                        **expected,
                        "raw_layer_files": len(raw_files),
                        "converted_source_files": result.files,
                        "converter_status": result.status
                    }
                )

        stage_done(
            "Qlib 数据转换",
            started,
            f"文件：{result.files} | 状态：{result.status}"
        )

        artifact_lineage = _register_qlib_lineage(
            request=request,
            provider_dir=provider_dir,
            expected_manifest=expected,
            output_role=(
                "reused" if result.status == "skipped" else "produced"
            ),
        )

    final_status = (
        "WARNING"
        if (
            coverage["status"] == "WARNING"
            or not first_issues.empty
            or not cleaner_issues.empty
            or not second_issues.empty
        )
        else "PASS"
    )

    # 新增：正常转换成功后生成 Qlib 参数文件
    qlib_config_export = None

    if final_status in {"PASS", "WARNING"}:
        qlib_config_export = _export_qlib_config(
            request=request,
            provider_dir=provider_dir,
            layer=layer,
        )

    return finish(
        final_status,
        provider_dir=provider_dir,
        coverage=coverage,
        qlib_config_export=qlib_config_export,
        conversion=result,
        artifact_lineage=artifact_lineage,
        first_issues=first_issues,
        cleaner_issues=cleaner_issues,
        second_issues=second_issues,
        reuse_mismatch=reasons
    )


def _run_pipeline_locked(
    request: PipelineRequest,
    allow_collect: bool = False,
    *,
    lock_manager: ResourceLockManager,
) -> dict:
    """执行 Pipeline，并持久化本次运行及阶段观测记录。"""
    context = {
        "run_id": None,
        "run_dir": None,
        "stages": [],
        "active_stage": None,
        "completed": False,
        "orchestrator": None,
        "lock_manager": lock_manager,
        "run_lease": None,
    }
    def _on_stage_change(records):
        context["stages"] = records
        _persist_stages(context)
    context["orchestrator"] = StageOrchestrator(on_change=_on_stage_change, lock_manager=lock_manager)
    token = _RUN_CONTEXT.set(context)

    try:
        try:
            record = run_record_registry.create_run(
                request=_request_record_summary(request, allow_collect)
            )
        except Exception as exc:
            print(f"[Observability] 无法创建运行记录，继续执行 Pipeline：{exc}", flush=True)
        else:
            context["run_id"] = record["run_id"]
            context["orchestrator"].run_id = record["run_id"]
            lease = lock_manager.lock(f"run-lease:{record['run_id']}", timeout=0.0)
            # A newly generated Run ID must have an exclusive lease. Failure
            # here is an execution error, not a telemetry-only failure.
            lease.acquire()
            context["run_lease"] = lease

        result = _run_pipeline_impl(request, allow_collect=allow_collect)

        # 防止未来新增的 return 路径遗漏 finish()。
        if context.get("run_id") and not context.get("completed"):
            try:
                run_record_registry.complete_run(
                    context["run_id"],
                    status=result.get("status", "UNKNOWN"),
                    result=_result_record_summary(result),
                )
                context["completed"] = True
            except Exception as exc:
                print(f"[Observability] Pipeline 完成记录写入失败：{exc}", flush=True)
        return result

    except Exception as exc:
        active = context.get("active_stage")
        if active is not None:
            stage_failed(active.name, active, exc)
        if context.get("run_id") and not context.get("completed"):
            try:
                run_record_registry.complete_run(
                    context["run_id"],
                    status="FAILED",
                    result={},
                    error="".join(traceback.format_exception_only(
                        type(exc), exc)).strip(),
                )
                context["completed"] = True
            except Exception as registry_exc:
                print(f"[Observability] 异常运行记录写入失败：{registry_exc}", flush=True)
        raise
    finally:
        lease = context.get("run_lease")
        if lease is not None:
            lease.release()
        _RUN_CONTEXT.reset(token)


def run_pipeline(
    request: PipelineRequest,
    allow_collect: bool = False
) -> dict:
    """Execute a Pipeline under a request-level lock and persist a Run lease."""
    lock_manager = _execution_lock_manager()
    request_fingerprint = canonical_fingerprint(
        _request_record_summary(request, allow_collect)
    )
    with lock_manager.lock(f"pipeline-request:{request_fingerprint}"):
        return _run_pipeline_locked(
            request, allow_collect=allow_collect, lock_manager=lock_manager
        )


# ============================================================
# 9. 用户交互
# ============================================================

def prompt_request() -> PipelineRequest:

    print("Pipeline 第一版仅支持日线（day）。")

    stocks = universe.select_universe_interactive()

    if not stocks:
        raise ValueError("股票池为空。")

    has_membership = any(
        stock.get("membership_intervals")
        for stock in stocks
    )

    if has_membership:
        print(
            "历史股票池：按成分股有效区间审计。"
        )
    else:
        print(
            "当前/自定义股票池：按研究区间及上市、退市日期审计。"
        )

    start = _parse_date(
        input("研究开始日期（YYYY-MM-DD）：").strip()
    )

    end = _parse_date(
        input("研究结束日期（YYYY-MM-DD）：").strip()
    )

    if start > end:
        raise ValueError("开始日期不能晚于结束日期。")

    choice = (
        input("复权方式（bfq/qfq/hfq，默认 bfq）：")
        .strip()
        .lower()
        or "bfq"
    )

    adjust = {
        "bfq": "",
        "qfq": "qfq",
        "hfq": "hfq"
    }.get(choice)

    if adjust is None:
        raise ValueError("复权方式仅支持 bfq、qfq、hfq。")

    return PipelineRequest(
        stocks=stocks,
        start_date=start,
        end_date=end,
        adjust=adjust
    )


# ============================================================
# 10. 主程序
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="A股日线 Pipeline"
    )

    parser.add_argument(
        "--yes-collect",
        action="store_true",
        help="允许 Pipeline 自动调用 Collector"
    )

    args = parser.parse_args()

    request = prompt_request()

    # 先根据用户输入的研究区间补齐并验证交易日历
    try:
        _ensure_trading_calendar(request)
    except Exception as exc:
        print(f"\n[Pipeline] 交易日历准备失败，停止运行：{exc}")
        return

    # 交易日历准备完成后，再执行数据覆盖审计
    initial = inspect_parquet(request)

    if initial["out_of_scope"]:
        print(
            f"\n审计排除：{len(initial['out_of_scope'])} "
            "只股票与研究区间无有效交集。"
        )

    allow_collect = False

    if initial["status"] == "COLLECTION_REQUIRED":

        print(
            f"\n需要补齐文件：{len(initial['repair_tasks'])}"
        )

        allow_collect = (
            args.yes_collect
            or input(
                "是否调用 Collector 补齐缺口？[y/N] "
            ).strip().lower() in {"y", "yes"}
        )

        if not allow_collect:

            missing = ", ".join(
                task["symbol"]
                for task in initial["repair_tasks"]
            )

            print(f"\n未采集证券：{missing}")

            choice = input(
                "请选择："
                "1=按现有有效历史继续；"
                "2=排除缺失证券后继续；"
                "3/回车=停止："
            ).strip()

            if choice == "1":

                request = PipelineRequest(
                    stocks=request.stocks,
                    start_date=request.start_date,
                    end_date=request.end_date,
                    adjust=request.adjust,
                    frequency=request.frequency,
                    gap_policy="per_security_history"
                )

            elif choice == "2":

                request = exclude_unavailable_stocks(
                    request,
                    initial
                )

                print(
                    f"本次排除：{request.excluded_symbols}"
                )

            else:
                print("已停止。")
                return

    result = run_pipeline(
        request,
        allow_collect=allow_collect
    )

    print(f"\nPipeline 结果：{result['status']}")

    if "provider_dir" in result:
        print(f"Qlib Provider：{result['provider_dir']}")

    if result["status"] == "COLLECTION_UNAVAILABLE":
        print("\n未能补齐的证券：")
        print(result.get("unresolved", []))


if __name__ == "__main__":
    main()
