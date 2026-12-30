"""Dataset manifest helpers for the opt-in daily-data pipeline.

This module is deliberately file based: it never alters Collector's DuckDB logs
and a manifest is trusted only after the corresponding Qlib files are checked.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterable


MANIFEST_NAME = ".pipeline_manifest.json"


def stock_fingerprint(symbols: Iterable[str]) -> str:
    """Return a stable fingerprint for a normalized, order-independent pool."""
    normalized = sorted({str(item).strip().zfill(6) for item in symbols})
    return hashlib.sha256("\n".join(normalized).encode("utf-8")).hexdigest()


def source_fingerprint(files: Iterable[Path]) -> str:
    """Fingerprint source file identity without loading market data into memory."""
    state = [(path.name, path.stat().st_size, path.stat().st_mtime_ns)
             for path in sorted(files)]
    return hashlib.sha256(json.dumps(state, ensure_ascii=False).encode("utf-8")).hexdigest()


def manifest_path(provider_dir: Path) -> Path:
    return Path(provider_dir) / MANIFEST_NAME


def load_manifest(provider_dir: Path) -> dict | None:
    path = manifest_path(provider_dir)
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def write_manifest(provider_dir: Path, manifest: dict) -> None:
    """Atomically write a manifest after the provider itself has been validated."""
    provider_dir = Path(provider_dir)
    provider_dir.mkdir(parents=True, exist_ok=True)
    target = manifest_path(provider_dir)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(
        manifest, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def validate_qlib_provider(provider_dir: Path) -> tuple[bool, str]:
    """Check Qlib calendar, instruments, and per-security feature bins."""

    root = Path(provider_dir)

    calendar_file = root / "calendars" / "day.txt"
    instruments_file = root / "instruments" / "all.txt"

    if not calendar_file.exists() or not instruments_file.exists():
        return False, "缺少 Qlib calendar 或 instruments 文件"

    calendar = [
        line
        for line in calendar_file.read_text(
            encoding="utf-8"
        ).splitlines()
        if line
    ]

    instruments = [
        line
        for line in instruments_file.read_text(
            encoding="utf-8"
        ).splitlines()
        if line
    ]

    if (
        not calendar
        or calendar != sorted(calendar)
        or len(calendar) != len(set(calendar))
    ):
        return False, "Qlib calendar 无效"

    if not instruments:
        return False, "Qlib instruments 为空"

    # 建立全局交易日历索引
    calendar_index = {
        date: index
        for index, date in enumerate(calendar)
    }

    for line in instruments:

        fields = line.split("\t")

        if len(fields) != 3:
            return False, f"无效 instrument 行：{line!r}"

        instrument, start_date, end_date = fields

        # 检查证券日期范围
        if (
            start_date not in calendar_index
            or end_date not in calendar_index
        ):
            return False, f"{instrument} 的日期范围不在 Qlib calendar 中"

        start_index = calendar_index[start_date]
        end_index = calendar_index[end_date]

        if start_index > end_index:
            return False, f"{instrument} 的日期范围无效"

        # Converter 使用小写目录名
        feature_dir = (
            root
            / "features"
            / instrument.lower()
        )

        bins = list(
            feature_dir.glob("*.day.bin")
        )

        if not bins:
            return False, f"{instrument} 缺少 feature bin"

        # Qlib 原生格式：
        # 1 个 float32 起始索引 + 对应区间的 feature 数据
        expected_size = (
            end_index - start_index + 2
        ) * 4

        for bin_file in bins:

            actual_size = bin_file.stat().st_size

            if actual_size != expected_size:
                return False, (
                    f"{instrument} 的 feature bin 大小错误："
                    f"{bin_file.name}，"
                    f"实际 {actual_size} bytes，"
                    f"预期 {expected_size} bytes"
                )

            # 检查文件头中的全局起始索引
            with bin_file.open("rb") as f:
                header = f.read(4)

            if len(header) != 4:
                return False, f"{instrument} 的 feature bin 文件头不完整"

            import struct

            stored_index = struct.unpack("<f", header)[0]

            if int(stored_index) != start_index:
                return False, (
                    f"{instrument} 的 feature bin 起始索引错误："
                    f"{bin_file.name}"
                )

    return True, "ok"


def can_reuse(provider_dir: Path, expected: dict) -> tuple[bool, list[str]]:
    """Manifest and physical-provider reuse gate; returns explicit mismatch reasons."""
    manifest = load_manifest(provider_dir)
    reasons: list[str] = []
    if manifest is None:
        reasons.append("缺少或无法读取 Pipeline manifest")
    else:
        for key in ("pool_fingerprint", "start_date", "end_date", "adjust", "frequency", "gap_policy", "excluded_symbols", "out_of_scope", "truncation", "source_fingerprint", "validation_version"):
            if manifest.get(key) != expected.get(key):
                reasons.append(f"{key} 不匹配")
    ok, message = validate_qlib_provider(provider_dir)
    if not ok:
        reasons.append(message)
    return not reasons, reasons
