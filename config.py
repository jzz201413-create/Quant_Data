"""
Quant_Data — Central Configuration

职责：
1. 管理项目路径与目录布局
2. 从 config.toml 加载用户可修改的配置
3. 管理数据源 Provider、存储、处理和输出适配器的选择
4. 保留旧版模块级常量，兼容现有 Collector / Validator / Cleaner 等模块

说明：
- 本文件只定义配置，不实现 Provider。
- 配置中填写 provider 名称，不代表对应 Provider 已经实现。
- 不会自动创建、覆盖或删除用户数据。
- 默认路径保持现有 Quant_Data 目录结构，避免破坏已验收的 D01。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
import os

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - compatibility for Python < 3.11
    tomllib = None


# =============================================================================
# 1. Project root and configuration file
# =============================================================================

# 新环境变量优先；保留旧变量名，兼容既有部署。
_ROOT_OVERRIDE = os.getenv("QUANT_DATA_ROOT") or os.getenv("ASHARE_QUANT_ROOT")
PROJECT_ROOT = Path(_ROOT_OVERRIDE or Path(__file__).resolve().parent).expanduser().resolve()

CONFIG_FILE = Path(
    os.getenv("QUANT_DATA_CONFIG", PROJECT_ROOT / "config.toml")
).expanduser()
if not CONFIG_FILE.is_absolute():
    CONFIG_FILE = (PROJECT_ROOT / CONFIG_FILE).resolve()


# =============================================================================
# 2. Default configuration
# =============================================================================

_DEFAULTS: dict[str, Any] = {
    "project": {
        "name": "Quant_Data",
        "timezone": "Asia/Shanghai",
    },
    "research": {
        "start_date": "19900101",
        "end_date": "auto",
        "default_universe": "current_all",
    },
    "sources": {
        "market": {
            "provider": "akshare",
            "api": "stock_zh_a_hist_em",
            "period": "daily",
        },
        "universe": {
            "provider": "akshare",
        },
        "calendar": {
            "provider": "akshare",
        },
        "metadata": {
            "provider": "akshare",
        },
    },
    "storage": {
        "database": {
            "backend": "duckdb",
            "path": "Database/ashare.duckdb",
        },
        "parquet": {
            "enabled": True,
            "root": "Data",
            "compression": "zstd",
        },
    },
    "processing": {
        "adjustment": {
            "default": "raw",
            "supported": ["raw", "qfq", "hfq"],
        },
        "validation": {
            "enabled": True,
            "strict": False,
        },
        "cleaning": {
            "enabled": True,
            "quarantine_invalid_rows": True,
        },
    },
    "exports": {
        "qlib": {
            "enabled": False,
            "output_path": "Data/Qlib",
        },
        "csv": {
            "enabled": False,
            "output_path": "Exports/CSV",
        },
        "parquet": {
            "enabled": True,
            "output_path": "Exports/Parquet",
        },
    },
    "collection": {
        "default_strategy": 1,
        "update_overlap_days": 5,
        "max_retries": 3,
        "request_delay_seconds": 0.8,
        "retry_base_seconds": 2,
        "default_stock_limit": 0,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归合并用户配置；用户配置只覆盖明确提供的字段。"""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _load_user_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    if tomllib is None:
        raise RuntimeError(
            "读取 config.toml 需要 Python 3.11+；当前环境没有 tomllib。"
        )
    with path.open("rb") as file:
        data = tomllib.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"配置文件格式错误：{path}")
    return data


def _resolve_path(value: str | Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (PROJECT_ROOT / path).resolve()


@dataclass(frozen=True)
class ProviderSettings:
    provider: str
    options: dict[str, Any]


@dataclass(frozen=True)
class SourceSettings:
    market: ProviderSettings
    universe: ProviderSettings
    calendar: ProviderSettings
    metadata: ProviderSettings


@dataclass(frozen=True)
class StorageSettings:
    database_backend: str
    database_path: Path
    parquet_enabled: bool
    parquet_root: Path
    parquet_compression: str


@dataclass(frozen=True)
class ProcessingSettings:
    default_adjustment: str
    supported_adjustments: tuple[str, ...]
    validation_enabled: bool
    validation_strict: bool
    cleaning_enabled: bool
    quarantine_invalid_rows: bool


@dataclass(frozen=True)
class ExportSettings:
    qlib_enabled: bool
    qlib_path: Path
    csv_enabled: bool
    csv_path: Path
    parquet_enabled: bool
    parquet_path: Path


@dataclass(frozen=True)
class AppSettings:
    project_name: str
    timezone: str
    research_start_date: str
    research_end_date: str
    default_universe: str
    sources: SourceSettings
    storage: StorageSettings
    processing: ProcessingSettings
    exports: ExportSettings
    collection: dict[str, Any]
    raw: dict[str, Any]


def load_settings(config_file: str | Path | None = None) -> AppSettings:
    """
    加载默认配置与用户 TOML 配置。

    优先级：内置默认值 < config.toml < 环境变量中的项目根目录。
    相对路径均相对于 PROJECT_ROOT 解析。
    """
    path = Path(config_file).expanduser() if config_file else CONFIG_FILE
    if not path.is_absolute():
        path = (PROJECT_ROOT / path).resolve()

    raw = _deep_merge(_DEFAULTS, _load_user_config(path))

    def provider(section: str) -> ProviderSettings:
        item = raw["sources"][section]
        return ProviderSettings(
            provider=str(item.get("provider", "")).strip(),
            options={k: v for k, v in item.items() if k != "provider"},
        )

    storage_raw = raw["storage"]
    db_raw = storage_raw["database"]
    parquet_raw = storage_raw["parquet"]
    processing_raw = raw["processing"]
    adjustment_raw = processing_raw["adjustment"]
    validation_raw = processing_raw["validation"]
    cleaning_raw = processing_raw["cleaning"]
    exports_raw = raw["exports"]

    settings = AppSettings(
        project_name=str(raw["project"]["name"]),
        timezone=str(raw["project"]["timezone"]),
        research_start_date=str(raw["research"]["start_date"]),
        research_end_date=str(raw["research"]["end_date"]),
        default_universe=str(raw["research"]["default_universe"]),
        sources=SourceSettings(
            market=provider("market"),
            universe=provider("universe"),
            calendar=provider("calendar"),
            metadata=provider("metadata"),
        ),
        storage=StorageSettings(
            database_backend=str(db_raw["backend"]),
            database_path=_resolve_path(db_raw["path"]),
            parquet_enabled=bool(parquet_raw["enabled"]),
            parquet_root=_resolve_path(parquet_raw["root"]),
            parquet_compression=str(parquet_raw["compression"]),
        ),
        processing=ProcessingSettings(
            default_adjustment=str(adjustment_raw["default"]),
            supported_adjustments=tuple(adjustment_raw["supported"]),
            validation_enabled=bool(validation_raw["enabled"]),
            validation_strict=bool(validation_raw["strict"]),
            cleaning_enabled=bool(cleaning_raw["enabled"]),
            quarantine_invalid_rows=bool(cleaning_raw["quarantine_invalid_rows"]),
        ),
        exports=ExportSettings(
            qlib_enabled=bool(exports_raw["qlib"]["enabled"]),
            qlib_path=_resolve_path(exports_raw["qlib"]["output_path"]),
            csv_enabled=bool(exports_raw["csv"]["enabled"]),
            csv_path=_resolve_path(exports_raw["csv"]["output_path"]),
            parquet_enabled=bool(exports_raw["parquet"]["enabled"]),
            parquet_path=_resolve_path(exports_raw["parquet"]["output_path"]),
        ),
        collection=dict(raw["collection"]),
        raw=raw,
    )
    validate_settings(settings)
    return settings


def validate_settings(settings: AppSettings) -> None:
    """检查配置自身的合法性，不检查数据源网络连通性。"""
    start = settings.research_start_date
    end = settings.research_end_date
    if len(start) != 8 or not start.isdigit():
        raise ValueError("research.start_date 必须采用 YYYYMMDD 格式。")
    if end != "auto" and (len(end) != 8 or not end.isdigit()):
        raise ValueError("research.end_date 必须采用 YYYYMMDD 或 auto。")

    providers = {
        "market": settings.sources.market.provider,
        "universe": settings.sources.universe.provider,
        "calendar": settings.sources.calendar.provider,
        "metadata": settings.sources.metadata.provider,
    }
    empty = [name for name, value in providers.items() if not value]
    if empty:
        raise ValueError(f"以下数据源 provider 未配置：{', '.join(empty)}")

    if settings.processing.default_adjustment not in {"raw", "qfq", "hfq"}:
        raise ValueError("processing.adjustment.default 只能是 raw、qfq 或 hfq。")
    if settings.processing.default_adjustment not in settings.processing.supported_adjustments:
        raise ValueError("默认复权方式必须包含在 supported 列表中。")

    collection = settings.collection
    if int(collection["update_overlap_days"]) < 0:
        raise ValueError("update_overlap_days 不能小于 0。")
    if int(collection["max_retries"]) < 0:
        raise ValueError("max_retries 不能小于 0。")
    if float(collection["request_delay_seconds"]) < 0:
        raise ValueError("request_delay_seconds 不能小于 0。")


SETTINGS = load_settings()


# =============================================================================
# 3. Canonical project paths
# =============================================================================

DATA_DIR = PROJECT_ROOT / "Data"

RAW_DATA_DIR = DATA_DIR / "Raw" / "Stock_Daily"
QFQ_DATA_DIR = DATA_DIR / "QFQ" / "Stock_Daily"
HFQ_DATA_DIR = DATA_DIR / "HFQ" / "Stock_Daily"

METADATA_DIR = DATA_DIR / "Metadata"
REPORT_DIR = DATA_DIR / "Reports"

DATABASE_DIR = SETTINGS.storage.database_path.parent
DATABASE_PATH = SETTINGS.storage.database_path

DAILY_COLLECTOR_LOG = METADATA_DIR / "daily_collector_log.csv"
QFQ_COLLECTOR_LOG = METADATA_DIR / "qfq_collector_log.csv"
HFQ_COLLECTOR_LOG = METADATA_DIR / "hfq_collector_log.csv"

# 内置 CSV 现在是默认数据源示例，不再是不可替换的硬编码前提。
HS300_CONSTITUENTS_FILE = _resolve_path(
    SETTINGS.sources.universe.options.get(
        "path", "Data/Metadata/hs300_constituents_weekly.csv"
    )
)

QLIB_DATA_DIR = SETTINGS.exports.qlib_path
UNIVERSE_DATA_DIR = DATA_DIR / "Universes"
MARKET_CAP_BUCKETS_DIR = UNIVERSE_DATA_DIR / "market_cap"


# =============================================================================
# 4. Research and universe compatibility settings
# =============================================================================

RESEARCH_START_DATE = SETTINGS.research_start_date
RESEARCH_END_DATE = SETTINGS.research_end_date

UniverseMode = Literal["current_all", "custom"]
DEFAULT_UNIVERSE: UniverseMode = SETTINGS.default_universe  # type: ignore[assignment]

UNIVERSE_OPTIONS = {
    "current_all": "当前全市场 A 股",
    "custom": "自定义股票池",
}


# =============================================================================
# 5. Data-source compatibility settings
# =============================================================================

# 新代码应读取 SETTINGS.sources.market；此别名仅为旧 Collector 保持兼容。
DATA_SOURCE = SETTINGS.sources.market.provider
DAILY_API_NAME = str(SETTINGS.sources.market.options.get("api", "stock_zh_a_hist_em"))
DAILY_PERIOD = str(SETTINGS.sources.market.options.get("period", "daily"))

DEFAULT_ADJUST = {
    "raw": "",
    "qfq": "qfq",
    "hfq": "hfq",
}[SETTINGS.processing.default_adjustment]

ADJUST_OPTIONS = {
    "": "不复权（旧接口）",
    "raw": "不复权",
    "qfq": "前复权",
    "hfq": "后复权",
}

ADJUST_DATA_DIRS = {
    "": RAW_DATA_DIR,
    "qfq": QFQ_DATA_DIR,
    "hfq": HFQ_DATA_DIR,
}

ADJUST_LOG_FILES = {
    "": DAILY_COLLECTOR_LOG,
    "qfq": QFQ_COLLECTOR_LOG,
    "hfq": HFQ_COLLECTOR_LOG,
}

ADJUST_DATASETS = {
    "": "stock_daily",
    "qfq": "stock_daily_qfq",
    "hfq": "stock_daily_hfq",
}


def normalize_adjustment_key(adjust: str) -> str:
    """Normalize public adjustment aliases to the legacy storage-map key."""
    aliases = {"raw": "", "bfq": "", "": "", "qfq": "qfq", "hfq": "hfq"}
    if not isinstance(adjust, str) or adjust.strip().lower() not in aliases:
        raise ValueError(f"不支持的复权方式：{adjust!r}；可选值：raw/qfq/hfq")
    return aliases[adjust.strip().lower()]


def get_adjustment_paths(adjust: str):
    """返回复权方式对应的数据目录、CSV 日志和 DuckDB dataset。"""
    key = normalize_adjustment_key(adjust)
    return ADJUST_DATA_DIRS[key], ADJUST_LOG_FILES[key], ADJUST_DATASETS[key]


# =============================================================================
# 6. Collection strategy and runtime parameters
# =============================================================================

@dataclass(frozen=True)
class CollectionStrategy:
    code: int
    name: str
    description: str
    backfill_history: bool
    update_recent: bool


COLLECTION_STRATEGIES = {
    1: CollectionStrategy(
        code=1,
        name="历史补齐 + 增量更新",
        description="检查历史起点缺口，并回溯最近数据进行更新。",
        backfill_history=True,
        update_recent=True,
    ),
    2: CollectionStrategy(
        code=2,
        name="仅增量更新",
        description="基于本地最新日期回溯更新，不主动补齐早期历史缺口。",
        backfill_history=False,
        update_recent=True,
    ),
}

DEFAULT_COLLECTION_STRATEGY = int(SETTINGS.collection["default_strategy"])
UPDATE_OVERLAP_DAYS = int(SETTINGS.collection["update_overlap_days"])
MAX_RETRIES = int(SETTINGS.collection["max_retries"])
REQUEST_DELAY_SECONDS = float(SETTINGS.collection["request_delay_seconds"])
RETRY_BASE_SECONDS = int(SETTINGS.collection["retry_base_seconds"])
DEFAULT_STOCK_LIMIT = int(SETTINGS.collection["default_stock_limit"])


def get_collection_strategy(choice: int) -> CollectionStrategy:
    if choice not in COLLECTION_STRATEGIES:
        raise ValueError(f"无效的采集策略：{choice}，请选择 1 或 2。")
    return COLLECTION_STRATEGIES[choice]


# =============================================================================
# 7. Field mapping compatibility
# =============================================================================

AKSHARE_COLUMN_MAP = {
    "日期": "trade_date",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
    "成交额": "amount",
    "振幅": "amplitude",
    "涨跌幅": "change_pct",
    "涨跌额": "change_amount",
    "换手率": "turnover",
}

DAILY_OUTPUT_COLUMNS = [
    "trade_date", "open", "close", "high", "low", "volume", "amount",
    "amplitude", "change_pct", "change_amount", "turnover", "symbol",
]


# =============================================================================
# 8. Directory initialization and legacy validation API
# =============================================================================

def ensure_project_directories() -> None:
    """只创建项目运行所需目录，不修改或删除任何已有数据。"""
    directories = [
        RAW_DATA_DIR,
        QFQ_DATA_DIR,
        HFQ_DATA_DIR,
        METADATA_DIR,
        REPORT_DIR,
        DATABASE_DIR,
        QLIB_DATA_DIR,
        UNIVERSE_DATA_DIR,
        MARKET_CAP_BUCKETS_DIR,
        SETTINGS.storage.parquet_root,
    ]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)


def validate_config() -> None:
    """保留旧版函数名，供现有模块和测试调用。"""
    validate_settings(SETTINGS)


if __name__ == "__main__":
    validate_config()
    ensure_project_directories()
    print("=" * 60)
    print(f"{SETTINGS.project_name} Configuration")
    print("=" * 60)
    print(f"项目根目录：{PROJECT_ROOT}")
    print(f"配置文件：{CONFIG_FILE}（存在：{CONFIG_FILE.exists()}）")
    print(f"行情数据源：{SETTINGS.sources.market.provider}")
    print(f"证券池数据源：{SETTINGS.sources.universe.provider}")
    print(f"交易日历数据源：{SETTINGS.sources.calendar.provider}")
    print(f"数据库：{DATABASE_PATH}")
    print(f"默认证券池：{DEFAULT_UNIVERSE}")
    print(f"Qlib 输出启用：{SETTINGS.exports.qlib_enabled}")
    print("=" * 60)
