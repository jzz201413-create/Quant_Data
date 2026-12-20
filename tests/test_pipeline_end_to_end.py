from datetime import date

import pandas as pd
import pytest

import pipeline
import cleaner
import validator
import config


# ============================================================
# 1. 测试数据
# ============================================================

def make_market_data(symbol: str) -> pd.DataFrame:
    """构造五个交易日的合法日线行情。"""

    dates = pd.to_datetime([
        "2026-01-05",
        "2026-01-06",
        "2026-01-07",
        "2026-01-08",
        "2026-01-09",
    ])

    close = [10.0, 10.2, 10.1, 10.3, 10.4]

    return pd.DataFrame({
        "trade_date": dates,
        "symbol": symbol,

        "open": [9.9, 10.0, 10.2, 10.0, 10.2],
        "high": [10.1, 10.3, 10.3, 10.4, 10.5],
        "low": [9.8, 9.9, 10.0, 9.9, 10.1],
        "close": close,

        "volume": [100000, 110000, 105000, 120000, 115000],
        "amount": [1000000, 1100000, 1050000, 1200000, 1150000],
    })


# ============================================================
# 2. Pipeline 测试环境
# ============================================================

@pytest.fixture
def pipeline_env(tmp_path, monkeypatch):
    """
    创建完全隔离的 Pipeline 测试环境。

    不使用正式行情目录、正式数据库和正式 Qlib 输出目录。
    """

    raw_dir = tmp_path / "Data" / "Raw" / "Stock_Daily"
    qlib_dir = tmp_path / "Data" / "Qlib"
    report_dir = tmp_path / "Data" / "Reports"
    database_dir = tmp_path / "Database"

    raw_dir.mkdir(parents=True)
    qlib_dir.mkdir(parents=True)
    report_dir.mkdir(parents=True)
    database_dir.mkdir(parents=True)

    # 构造两只股票的原始行情
    for symbol in ["600000", "000001"]:
        frame = make_market_data(symbol)

        frame.to_parquet(
            raw_dir / f"{symbol}.parquet",
            index=False
        )

    # Pipeline 数据目录重定向
    monkeypatch.setattr(
        pipeline,
        "_raw_dir",
        lambda adjust: raw_dir
    )

    # Pipeline 输出目录重定向
    monkeypatch.setattr(
        config,
        "QLIB_DATA_DIR",
        qlib_dir
    )

    monkeypatch.setattr(
        config,
        "REPORT_DIR",
        report_dir
    )

    # 不访问正式数据库
    empty_metadata = pd.DataFrame(
        columns=[
            "symbol",
            "list_date",
            "delist_date"
        ]
    )

    monkeypatch.setattr(
        validator,
        "load_stock_metadata",
        lambda *args, **kwargs: empty_metadata.copy()
    )

    monkeypatch.setattr(
        cleaner,
        "load_metadata",
        lambda: {}
    )

    # 使用测试行情自身的日期作为测试交易日历
    test_dates = pd.to_datetime([
        "2026-01-05",
        "2026-01-06",
        "2026-01-07",
        "2026-01-08",
        "2026-01-09",
    ])

    monkeypatch.setattr(
        validator,
        "load_trading_calendar",
        lambda *args, **kwargs: (
            set(test_dates),
            "trading_calendar"
        )
    )

    # 不执行正式 Qlib 配置文件导出
    monkeypatch.setattr(
        pipeline,
        "_export_qlib_config",
        lambda **kwargs: {
            "status": "SUCCESS",
            "output_dir": tmp_path / "Qlib_Config"
        }
    )

    request = pipeline.PipelineRequest(
        stocks=[
            {"symbol": "600000"},
            {"symbol": "000001"},
        ],
        start_date=date(2026, 1, 5),
        end_date=date(2026, 1, 9),
        adjust="",
    )

    return {
        "root": tmp_path,
        "raw_dir": raw_dir,
        "qlib_dir": qlib_dir,
        "report_dir": report_dir,
        "request": request,
    }


# ============================================================
# 3. E2E-01：完整数据链路
# ============================================================

def test_pipeline_full_end_to_end(pipeline_env):

    request = pipeline_env["request"]

    result = pipeline.run_pipeline(request)

    # Pipeline 应完成完整处理
    assert result["status"] in {"PASS", "WARNING"}

    # Qlib Provider 应生成
    provider_dir = result["provider_dir"]

    assert provider_dir.exists()

    assert (
        provider_dir / "calendars" / "day.txt"
    ).exists()

    assert (
        provider_dir / "instruments" / "all.txt"
    ).exists()

    assert (
        provider_dir / "features"
    ).exists()

    # Pipeline Manifest 应生成
    assert (
        provider_dir / ".pipeline_manifest.json"
    ).exists()

    # Converter Manifest 应生成
    assert (
        provider_dir / ".qlib_converter_manifest.json"
    ).exists()

    # 两只股票都应进入 Qlib Provider
    instruments = (
        provider_dir / "instruments" / "all.txt"
    ).read_text(encoding="utf-8")

    assert "SH600000" in instruments
    assert "SZ000001" in instruments


# ============================================================
# 4. E2E-02：Pipeline 缓存复用
# ============================================================

def test_pipeline_cache_reuse(pipeline_env, monkeypatch):

    request = pipeline_env["request"]

    conversion_calls = []

    original_convert = pipeline.qlib_converter.convert_source

    def tracked_convert(*args, **kwargs):

        conversion_calls.append(args)

        return original_convert(*args, **kwargs)

    monkeypatch.setattr(
        pipeline.qlib_converter,
        "convert_source",
        tracked_convert
    )

    # 第一次运行：应执行真实转换
    first = pipeline.run_pipeline(request)

    assert first["status"] in {"PASS", "WARNING"}

    assert len(conversion_calls) == 1

    # 第二次运行：应命中 Pipeline Manifest
    second = pipeline.run_pipeline(request)

    assert second["status"] == "reused"

    # 第二次运行不应再次调用 Converter
    assert len(conversion_calls) == 1

    assert (
        second["provider_dir"]
        == first["provider_dir"]
    )


# ============================================================
# 5. E2E-03：第一轮 Validator 阻断
# ============================================================

def test_pipeline_blocks_on_first_validation(
    pipeline_env,
    monkeypatch
):

    request = pipeline_env["request"]

    # 构造结构性错误
    fake_issues = pd.DataFrame([{
        "dataset": "Raw",
        "symbol": "600000",
        "category": "missing_columns",
        "severity": "critical",
        "count": 1,
        "detail": "测试注入：缺少字段"
    }])

    fake_summary = pd.DataFrame()
    fake_coverage = pd.DataFrame()

    # 记录 Cleaner 是否被执行
    cleaner_calls = []

    def fake_cleaner(*args, **kwargs):

        cleaner_calls.append(True)

        raise AssertionError(
            "第一轮 Validator 阻断后不应执行 Cleaner"
        )

    # 替换 Validator 第一轮结果
    monkeypatch.setattr(
        validator,
        "run_audit",
        lambda **kwargs: (
            fake_summary,
            fake_coverage,
            fake_issues
        )
    )

    monkeypatch.setattr(
        cleaner,
        "run_cleaner",
        fake_cleaner
    )

    result = pipeline.run_pipeline(request)

    assert result["status"] == "BLOCKED_FIRST_VALIDATION"

    # Cleaner 不应执行
    assert cleaner_calls == []

    # 不应生成 Qlib Provider
    provider_root = pipeline_env["qlib_dir"]

    assert not list(
        provider_root.rglob("calendars/day.txt")
    )
