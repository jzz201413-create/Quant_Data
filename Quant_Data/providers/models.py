"""Canonical, versioned data contracts shared across Quant_Data modules.

The market-data contract is the single authority for daily A-share bar
structure. Provider adapters translate vendor schemas into this representation;
consumers validate against it instead of maintaining independent field lists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

import pandas as pd


MARKET_DAILY_SCHEMA_VERSION = "1.0.0"

# Required means the column must exist. Nullable describes whether individual
# rows may contain null values; numeric nulls remain representable so the
# Validator/Cleaner can classify and quarantine data-quality defects.
MARKET_DAILY_COLUMNS = (
    "trade_date",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "adjust",
)

OPTIONAL_MARKET_DAILY_COLUMNS = (
    "amplitude",
    "change_pct",
    "change_amount",
    "turnover",
)

CANONICAL_MARKET_DAILY_COLUMNS = (
    *MARKET_DAILY_COLUMNS,
    *OPTIONAL_MARKET_DAILY_COLUMNS,
)

MARKET_DAILY_PRIMARY_KEY = ("symbol", "trade_date")
SUPPORTED_ADJUSTMENTS = ("raw", "qfq", "hfq")
_ADJUSTMENT_ALIASES = {
    "": "raw",
    "raw": "raw",
    "bfq": "raw",
    "none": "raw",
    "unadjusted": "raw",
    "qfq": "qfq",
    "hfq": "hfq",
}


@dataclass(frozen=True)
class FieldSpec:
    """Machine-readable field definition for the canonical daily schema."""

    name: str
    logical_type: Literal["date", "symbol", "float64", "string"]
    required: bool = True
    nullable: bool = False
    description: str = ""


MARKET_DAILY_FIELD_SPECS = (
    FieldSpec("trade_date", "date", description="交易日，规范化为 pandas Timestamp。"),
    FieldSpec("symbol", "symbol", description="六位证券代码；与 trade_date 组成数据集内主键。"),
    FieldSpec("open", "float64", nullable=True, description="开盘价。"),
    FieldSpec("high", "float64", nullable=True, description="最高价。"),
    FieldSpec("low", "float64", nullable=True, description="最低价。"),
    FieldSpec("close", "float64", nullable=True, description="收盘价。"),
    FieldSpec("volume", "float64", nullable=True, description="成交量，单位沿用数据源标准化后的股。"),
    FieldSpec("amount", "float64", nullable=True, description="成交额，单位沿用数据源标准化后的人民币元。"),
    FieldSpec("adjust", "string", description="复权层：raw、qfq 或 hfq。"),
    FieldSpec("amplitude", "float64", required=False, nullable=True, description="振幅。"),
    FieldSpec("change_pct", "float64", required=False, nullable=True, description="涨跌幅。"),
    FieldSpec("change_amount", "float64", required=False, nullable=True, description="涨跌额。"),
    FieldSpec("turnover", "float64", required=False, nullable=True, description="换手率。"),
)


@dataclass(frozen=True)
class StockRecord:
    """One security in a universe."""

    symbol: str
    name: str = ""
    exchange: str = "UNKNOWN"
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result = dict(self.extra)
        result.update({"symbol": self.symbol, "name": self.name, "exchange": self.exchange})
        return result


@dataclass(frozen=True)
class StockMetadata:
    """Listing metadata used to bound a security's collection period."""

    symbol: str
    name: str = ""
    list_date: date | None = None
    delist_date: date | None = None
    exchange: str = "UNKNOWN"


def normalize_adjustment(value: Any) -> str:
    """Normalize legacy adjustment aliases to raw/qfq/hfq."""

    if value is None or (not isinstance(value, str) and pd.isna(value)):
        raise ValueError("Adjustment value cannot be null.")
    key = str(value).strip().lower()
    try:
        return _ADJUSTMENT_ALIASES[key]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported adjustment {value!r}; expected one of {SUPPORTED_ADJUSTMENTS}."
        ) from exc


def normalize_symbol(value: Any) -> str:
    """Normalize a six-digit A-share symbol without guessing malformed values."""

    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null"}:
        raise ValueError(f"Invalid canonical security symbol: {value!r}.")
    if text.endswith(".0"):
        text = text[:-2]
    text = text.zfill(6)
    if not re.fullmatch(r"\d{6}", text):
        raise ValueError(f"Invalid canonical security symbol: {value!r}.")
    return text


def validate_market_daily_frame(
    frame: pd.DataFrame,
    *,
    requested_symbol: str | None = None,
    requested_adjust: str | None = None,
    require_unique_key: bool = True,
) -> pd.DataFrame:
    """Validate and normalize a frame to Canonical Market Daily Schema v1.

    Required columns must be present. Optional metrics are materialized as
    nullable columns, so every successful result has a stable canonical shape.
    Vendor-specific column renaming is deliberately the provider adapter's job.
    """

    if not isinstance(frame, pd.DataFrame):
        raise TypeError("Market data must be a pandas DataFrame.")

    missing = [column for column in MARKET_DAILY_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"Market data is missing canonical columns: {missing}")

    result = frame.copy()
    for column in OPTIONAL_MARKET_DAILY_COLUMNS:
        if column not in result.columns:
            result[column] = pd.NA

    # Keep only contract fields in a deterministic order. Extra vendor fields
    # must be retained separately by a provider, not leaked into core storage.
    result = result.loc[:, list(CANONICAL_MARKET_DAILY_COLUMNS)]

    # Validate requested identity even when a provider has no rows to return.
    expected_symbol = normalize_symbol(requested_symbol) if requested_symbol is not None else None
    expected_adjust = normalize_adjustment(requested_adjust) if requested_adjust is not None else None

    if result.empty:
        result["trade_date"] = pd.to_datetime(result["trade_date"], errors="coerce")
        result["symbol"] = result["symbol"].astype("string")
        result["adjust"] = result["adjust"].astype("string")
        for column in (
            "open", "high", "low", "close", "volume", "amount",
            *OPTIONAL_MARKET_DAILY_COLUMNS,
        ):
            result[column] = pd.to_numeric(result[column], errors="coerce").astype("float64")
        return result.reset_index(drop=True)

    dates = pd.to_datetime(result["trade_date"], errors="coerce")
    if dates.isna().any():
        raise ValueError("trade_date contains invalid or missing values.")
    result["trade_date"] = dates.dt.normalize()

    try:
        result["symbol"] = result["symbol"].map(normalize_symbol)
    except ValueError as exc:
        raise ValueError(f"symbol contains an invalid value: {exc}") from exc

    if expected_symbol is not None:
        if not result["symbol"].eq(expected_symbol).all():
            raise ValueError(f"Provider returned symbols other than requested {expected_symbol}.")

    try:
        result["adjust"] = result["adjust"].map(normalize_adjustment)
    except ValueError as exc:
        raise ValueError(f"adjust contains an invalid value: {exc}") from exc

    if expected_adjust is not None:
        if not result["adjust"].eq(expected_adjust).all():
            raise ValueError(
                f"Provider returned adjustment values other than {expected_adjust!r}."
            )
    if result["adjust"].nunique(dropna=False) != 1:
        raise ValueError("A market-data frame must contain exactly one adjustment layer.")

    result["symbol"] = result["symbol"].astype("string")
    result["adjust"] = result["adjust"].astype("string")

    numeric_columns = (
        "open", "high", "low", "close", "volume", "amount",
        *OPTIONAL_MARKET_DAILY_COLUMNS,
    )
    for column in numeric_columns:
        result[column] = pd.to_numeric(result[column], errors="coerce").astype("float64")

    if require_unique_key and result.duplicated(list(MARKET_DAILY_PRIMARY_KEY)).any():
        duplicates = int(result.duplicated(list(MARKET_DAILY_PRIMARY_KEY), keep=False).sum())
        raise ValueError(
            f"Market data contains duplicate primary keys {MARKET_DAILY_PRIMARY_KEY}: "
            f"{duplicates} rows."
        )

    return result.sort_values(list(MARKET_DAILY_PRIMARY_KEY)).reset_index(drop=True)
