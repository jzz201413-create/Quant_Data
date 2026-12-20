"""
Quant_Data — Pipeline Run Registry

职责：
1. 为每次 Pipeline 运行创建唯一记录
2. 持久化运行参数、阶段信息、产物和最终结果
3. 支持更新运行记录
4. 支持完成运行并计算总耗时
5. 支持按 run_id 查询历史运行
6. 使用原子写入，避免记录文件损坏

注意：
- 本模块独立于 pipeline.py。
- D07.1 只实现 Registry，不负责 Pipeline 集成。
- 每次运行对应一个独立 JSON 文件。
"""

from __future__ import annotations

import json
import inspect
import os
import re
import tempfile
import uuid

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from execution.models import StatusTransition
from execution.locks import FileLock
from execution.state_machine import (
    InvalidStateTransitionError,
    category_for_legacy_status,
    transition_run,
)


# ============================================================
# 1. Exceptions
# ============================================================

class RunRegistryError(Exception):
    """Run Registry 基础异常。"""


class RunNotFoundError(RunRegistryError):
    """指定的运行记录不存在。"""


class RunRecordCorruptError(RunRegistryError):
    """运行记录文件损坏或结构不合法。"""


class RunAlreadyCompletedError(RunRegistryError):
    """尝试修改已经完成的运行记录。"""


# ============================================================
# 2. Constants
# ============================================================

RECORD_VERSION = 1

PROTECTED_FIELDS = {
    "run_id",
    "record_version",
    "started_at",
    "status",
    "status_category",
    "status_history",
    "finished_at",
    "duration_seconds",
    "updated_at",
}

ALLOWED_UPDATE_FIELDS = {
    "request",
    "stages",
    "artifacts",
    "result",
    "error",
}


# ============================================================
# 3. Path management
# ============================================================

def get_default_run_dir() -> Path:
    """
    获取默认运行记录目录。

    默认：
        PROJECT_ROOT / pipeline_runs
    """

    from config import PROJECT_ROOT

    return Path(PROJECT_ROOT) / "pipeline_runs"


def _resolve_run_dir(
    run_dir: str | Path | None = None,
) -> Path:

    if run_dir is None:
        return get_default_run_dir()

    return Path(run_dir).expanduser().resolve()


def _get_record_path(
    run_id: str,
    run_dir: str | Path | None = None,
) -> Path:
    """
    根据 run_id 获取 JSON 文件路径。
    """

    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run_id 必须是非空字符串。")

    # 防止路径穿越
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError(f"非法 run_id：{run_id}")

    directory = _resolve_run_dir(run_dir)

    return directory / f"{run_id}.json"


# ============================================================
# 4. Time utilities
# ============================================================

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp() -> str:
    return _now_utc().isoformat()


def _parse_timestamp(value: str) -> datetime:

    if not isinstance(value, str):
        raise ValueError("时间戳必须是字符串。")

    parsed = datetime.fromisoformat(value)

    if parsed.tzinfo is None:
        raise ValueError("时间戳必须包含时区信息。")

    return parsed


def _generate_run_id() -> str:
    """
    生成唯一运行 ID。

    格式：
        YYYYMMDDTHHMMSSffffffZ_<UUID>
    """

    timestamp = _now_utc().strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    unique_suffix = uuid.uuid4().hex[:8]

    return f"{timestamp}_{unique_suffix}"


# ============================================================
# 5. Atomic JSON writer
# ============================================================

def _atomic_write_json(
    path: Path,
    data: dict[str, Any],
) -> None:
    """
    原子写入 JSON。

    流程：
        1. 在目标目录创建临时文件
        2. 写入 JSON
        3. flush
        4. fsync
        5. os.replace 替换正式文件

    如果写入失败：
        - 保留原有正式文件
        - 尝试清理临时文件
    """

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_path: Path | None = None

    try:

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            suffix=".tmp",
            prefix=f".{path.stem}_",
            dir=path.parent,
            delete=False,
        ) as temp_file:

            temp_path = Path(temp_file.name)

            json.dump(
                data,
                temp_file,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )

            temp_file.write("\n")

            temp_file.flush()

            os.fsync(temp_file.fileno())

        # Windows 下必须确保临时文件句柄已经关闭
        os.replace(
            temp_path,
            path,
        )

        temp_path = None

    finally:

        if temp_path is not None:

            try:
                temp_path.unlink(missing_ok=True)

            except OSError:
                pass


# ============================================================
# 6. JSON reader
# ============================================================

def _read_json(path: Path) -> dict[str, Any]:
    """
    读取并验证运行记录。
    """

    try:

        with path.open(
            "r",
            encoding="utf-8",
        ) as file:

            data = json.load(file)

    except (
        json.JSONDecodeError,
        UnicodeDecodeError,
        OSError,
    ) as exc:

        raise RunRecordCorruptError(
            f"无法读取运行记录：{path}；原因：{exc}"
        ) from exc

    if not isinstance(data, dict):

        raise RunRecordCorruptError(
            f"运行记录必须是 JSON Object：{path}"
        )

    required_fields = {
        "run_id",
        "record_version",
        "status",
        "started_at",
        "finished_at",
        "duration_seconds",
        "request",
        "stages",
        "artifacts",
        "result",
        "error",
    }

    missing = required_fields - data.keys()

    if missing:

        raise RunRecordCorruptError(
            f"运行记录缺少必要字段：{sorted(missing)}"
        )

    if data["run_id"] != path.stem:

        raise RunRecordCorruptError(
            f"run_id 与文件名不匹配：{path}"
        )

    # D09.1 backward compatibility: old records have neither field.
    # Keep the original legacy status untouched; derive its canonical category.
    data.setdefault(
        "status_category",
        category_for_legacy_status(data["status"]).value,
    )
    data.setdefault("status_history", [])

    if not isinstance(data["status_history"], list):
        raise RunRecordCorruptError(
            f"运行记录 status_history 必须是 JSON Array：{path}"
        )

    return data


def _run_record_locked(method):
    """Protect Run read-modify-write transactions across threads/processes."""
    def wrapped(run_id, *args, **kwargs):
        bound = inspect.signature(method).bind_partial(run_id, *args, **kwargs)
        run_dir = bound.arguments.get("run_dir")
        path = _get_record_path(run_id, run_dir)
        lock_path = path.parent / ".locks" / f"{run_id}.run.lock"
        with FileLock(lock_path, timeout=30.0):
            return method(run_id, *args, **kwargs)
    wrapped.__name__ = method.__name__
    wrapped.__doc__ = method.__doc__
    return wrapped


# ============================================================
# 7. Create run
# ============================================================

def create_run(
    request: dict[str, Any] | None = None,
    run_dir: str | Path | None = None,
) -> dict[str, Any]:
    """
    创建新的 Pipeline 运行记录。

    Parameters
    ----------
    request:
        本次 Pipeline 运行参数。

    run_dir:
        自定义记录目录。
        不传入时使用 PROJECT_ROOT/pipeline_runs。

    Returns
    -------
    dict
        新建的运行记录。
    """

    if request is None:
        request = {}

    if not isinstance(request, dict):
        raise TypeError("request 必须是 dict。")

    if not isinstance(request, dict):
        raise TypeError("request 必须是 dict。")

    started_at = _timestamp()

    run_id = _generate_run_id()

    record = {
        "record_version": RECORD_VERSION,

        "run_id": run_id,

        "status": "RUNNING",

        "status_category": "RUNNING",

        "status_history": [
            StatusTransition.now(
                None,
                "RUNNING",
                reason="Run created and entered execution.",
            ).to_dict()
        ],

        "started_at": started_at,

        "finished_at": None,

        "duration_seconds": None,

        "updated_at": started_at,

        "request": request,

        "stages": [],

        "artifacts": {},

        "result": {},

        "error": None,
    }

    path = _get_record_path(
        run_id,
        run_dir,
    )

    _atomic_write_json(
        path,
        record,
    )

    return record


# ============================================================
# 8. Update run
# ============================================================

@_run_record_locked
def update_run(
    run_id: str,
    updates: dict[str, Any],
    run_dir: str | Path | None = None,
) -> dict[str, Any]:
    """
    更新尚未完成的运行记录。

    允许更新：
        request
        stages
        artifacts
        result
        error

    不允许直接修改：
        run_id
        status
        started_at
        finished_at
        duration_seconds
        updated_at
    """

    if not isinstance(updates, dict):
        raise TypeError("updates 必须是 dict。")

    invalid_fields = set(updates) - ALLOWED_UPDATE_FIELDS

    if invalid_fields:

        raise ValueError(
            f"不允许更新以下字段：{sorted(invalid_fields)}"
        )

    path = _get_record_path(
        run_id,
        run_dir,
    )

    if not path.exists():

        raise RunNotFoundError(
            f"运行记录不存在：{run_id}"
        )

    record = _read_json(path)

    if record["status"] != "RUNNING":

        raise RunAlreadyCompletedError(
            f"运行记录已经结束，不能继续更新：{run_id}"
        )

    updated_record = {
        **record,
        **updates,
        "updated_at": _timestamp(),
    }

    _atomic_write_json(
        path,
        updated_record,
    )

    return updated_record


# ============================================================
# 9. Complete run
# ============================================================

@_run_record_locked
def complete_run(
    run_id: str,
    status: str,
    result: dict[str, Any] | None = None,
    error: str | None = None,
    stages: list[dict[str, Any]] | None = None,
    run_dir: str | Path | None = None,
) -> dict[str, Any]:
    """
    完成一次 Pipeline 运行。

    status:
        PASS
        WARNING
        BLOCKED_FIRST_VALIDATION
        reused
        等 Pipeline 最终状态。

    Registry 不强制限制状态名称，
    以兼容 Pipeline 当前已有状态。
    """

    if not isinstance(status, str) or not status.strip():

        raise ValueError("status 必须是非空字符串。")

    if result is not None and not isinstance(result, dict):
        raise TypeError("result 必须是 dict 或 None。")

    if error is not None and not isinstance(error, str):
        raise TypeError("error 必须是字符串或 None。")
    if stages is not None and not isinstance(stages, list):
        raise TypeError("stages 必须是 list 或 None。")

    path = _get_record_path(
        run_id,
        run_dir,
    )

    if not path.exists():

        raise RunNotFoundError(
            f"运行记录不存在：{run_id}"
        )

    record = _read_json(path)

    if record["status"] != "RUNNING":

        raise RunAlreadyCompletedError(
            f"运行记录已经完成：{run_id}"
        )

    finished_at = _now_utc()

    started_at = _parse_timestamp(
        record["started_at"]
    )

    duration_seconds = max(
        0.0,
        (finished_at - started_at).total_seconds(),
    )

    legacy_status = status.strip()
    canonical_category = category_for_legacy_status(legacy_status)

    try:
        transition = transition_run(
            record.get("status_category", "RUNNING"),
            canonical_category.value,
            reason=f"Pipeline completed with legacy status: {legacy_status}",
            timestamp=finished_at.isoformat(),
        )
    except InvalidStateTransitionError as exc:
        raise ValueError(str(exc)) from exc

    completed_record = {
        **record,

        # Preserve the exact Pipeline-facing status for backward compatibility.
        "status": legacy_status,

        "status_category": canonical_category.value,

        "status_history": [
            *record.get("status_history", []),
            transition.to_dict(),
        ],

        "finished_at": finished_at.isoformat(),

        "duration_seconds": round(
            duration_seconds,
            6,
        ),

        "updated_at": finished_at.isoformat(),
    }

    if stages is not None:
        completed_record["stages"] = stages
    if result is not None:
        completed_record["result"] = result

    if error is not None:
        completed_record["error"] = error

    _atomic_write_json(
        path,
        completed_record,
    )

    return completed_record


# ============================================================
# 10. Load run
# ============================================================

def load_run(
    run_id: str,
    run_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    """
    根据 run_id 加载历史运行记录。

    Returns
    -------
    dict:
        找到记录时返回完整记录。

    None:
        记录不存在。

    RunRecordCorruptError:
        文件存在但内容损坏。
    """

    path = _get_record_path(
        run_id,
        run_dir,
    )

    if not path.exists():
        return None

    record = _read_json(path)

    return record


# ============================================================
# 11. List run history
# ============================================================

def list_runs(
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    run_dir: str | Path | None = None,
) -> dict[str, Any]:
    """
    查询 Pipeline 运行历史，默认按开始时间倒序排列。

    Parameters
    ----------
    status:
        可选的精确状态筛选，例如 PASS、WARNING、FAILED。
        不传入时返回所有状态。

    limit:
        当前页最大记录数，必须是正整数。

    offset:
        分页偏移量，从 0 开始，必须是非负整数。

    run_dir:
        运行记录目录；不传入时使用默认目录。

    Returns
    -------
    dict:
        {
            "total": 匹配条件的记录总数,
            "limit": 当前页大小,
            "offset": 当前页偏移,
            "runs": 当前页运行摘要列表
        }

    Notes
    -----
    列表仅返回摘要。需要查看 stages、artifacts 和 result 时，
    使用 load_run(run_id) 读取完整记录。
    """

    if status is not None:
        if not isinstance(status, str) or not status.strip():
            raise ValueError("status 必须是非空字符串或 None。")
        status = status.strip()

    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("limit 必须是正整数。")

    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset 必须是非负整数。")

    directory = _resolve_run_dir(run_dir)

    if not directory.exists():
        return {
            "total": 0,
            "limit": limit,
            "offset": offset,
            "runs": [],
        }

    if not directory.is_dir():
        raise NotADirectoryError(f"运行记录路径不是目录：{directory}")

    records: list[dict[str, Any]] = []

    for path in directory.glob("*.json"):
        record = _read_json(path)

        if status is not None and record["status"] != status:
            continue

        stages = record.get("stages", [])
        if not isinstance(stages, list):
            raise RunRecordCorruptError(
                f"运行记录 stages 必须是 JSON Array：{path}"
            )

        records.append({
            "run_id": record["run_id"],
            "status": record["status"],
            "started_at": record["started_at"],
            "finished_at": record["finished_at"],
            "duration_seconds": record["duration_seconds"],
            "request": record["request"],
            "stage_count": len(stages),
            "error": record["error"],
        })

    # ISO 8601 UTC 时间戳按字符串排序即可；run_id 作为稳定的次级排序键。
    records.sort(
        key=lambda item: (item["started_at"], item["run_id"]),
        reverse=True,
    )

    total = len(records)
    page = records[offset:offset + limit]

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "runs": page,
    }
