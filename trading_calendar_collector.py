
"""
AShare_Quant - Trading Calendar Collector

职责：
1. 检查 DuckDB 中已有的交易日历
2. 从 AKShare 获取 A 股市场交易日历
3. 对比指定研究区间，识别缺失日期
4. 仅补入数据库中不存在的交易日期
5. 补齐后重新验证日期覆盖情况

数据来源：
    AKShare calendar_trade_date_hist_sina
    旧版本兼容 tool_trade_date_hist_sina

数据库：
    Database/ashare.duckdb

数据表：
    trading_calendar

只保存交易日期，不保存指数 OHLC 行情。
不会修改 stock_daily、index_daily 或任何 Parquet 文件。
"""

import argparse
import time
from datetime import datetime, timedelta
from pathlib import Path

from providers.factory import create_provider
import duckdb
import pandas as pd

import config
from execution.locks import FileLock


# ============================================================
# 1. 基础配置
# ============================================================

TABLE_NAME = "trading_calendar"

# 扩展外部日历查询边界，用于证明研究区间首尾均被数据源覆盖。
# 31 个自然日足以跨越周末及常见的春节等长假。
CALENDAR_BOUNDARY_BUFFER_DAYS = 31

# 默认研究区间跟随 config.py
DEFAULT_START_DATE = config.RESEARCH_START_DATE

DEFAULT_END_DATE = (
    datetime.now().strftime("%Y%m%d")
    if str(config.RESEARCH_END_DATE).lower() == "auto"
    else config.RESEARCH_END_DATE
)


# ============================================================
# 2. 日期标准化
# ============================================================

def normalize_date(value):
    """将日期统一为 pandas Timestamp。"""

    return pd.to_datetime(
        value,
        errors="raise"
    ).normalize()


def format_date(value):
    """格式化日期。"""

    return normalize_date(value).strftime("%Y-%m-%d")


# ============================================================
# 3. 数据库初始化
# ============================================================

def ensure_calendar_table(con):
    """
    创建独立交易日历表。

    使用 IF NOT EXISTS，不删除已有数据。
    """

    con.execute("""
        CREATE TABLE IF NOT EXISTS trading_calendar (
            trade_date DATE PRIMARY KEY,
            source VARCHAR,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)


# ============================================================
# 4. 检查数据库现有日历
# ============================================================

def inspect_database_calendar(
    con,
    start_date,
    end_date
):
    """
    检查数据库中指定区间已有的交易日期。

    返回：
        set[date]
    """

    ensure_calendar_table(con)

    df = con.execute(
        """
        SELECT trade_date
        FROM trading_calendar
        WHERE trade_date BETWEEN ? AND ?
        ORDER BY trade_date
        """,
        [
            start_date.date(),
            end_date.date()
        ]
    ).fetchdf()

    if df.empty:
        dates = set()
    else:
        dates = set(
            pd.to_datetime(
                df["trade_date"]
            ).dt.normalize()
        )

    print("\n" + "=" * 65)
    print("数据库交易日历检查")
    print("=" * 65)

    print(f"数据库：{config.DATABASE_PATH}")
    print(f"检查区间：{start_date.date()} - {end_date.date()}")
    print(f"已有交易日期：{len(dates)}")

    if dates:
        print(f"最早日期：{min(dates).date()}")
        print(f"最晚日期：{max(dates).date()}")
    else:
        print("数据库中尚无该区间的交易日历记录。")

    print("=" * 65)

    return dates


# ============================================================
# 5. 获取外部交易日历
# ============================================================

def fetch_market_calendar(start_date=None, end_date=None):
    """
    通过 CalendarProvider 获取 A 股交易日历。

    返回：
        pd.DataFrame: 包含 trade_date 列
        str: 数据来源标识
    """

    print("\n[IndexCalendar] 正在获取外部交易日历...")

    provider = create_provider("calendar")

    # Provider 要求 datetime.date，而不是 pandas Timestamp
    if start_date is None:
        start = datetime.min.date()
    else:
        start = normalize_date(start_date).date()

    if end_date is None:
        end = datetime.max.date()
    else:
        end = normalize_date(end_date).date()

    trade_dates = provider.get_trade_dates(
        start_date=start,
        end_date=end,
        exchange="SSE"
    )

    if not trade_dates:
        raise RuntimeError("外部交易日历接口返回空数据。")

    df = pd.DataFrame({
        "trade_date": pd.to_datetime(trade_dates).normalize()
    })

    df = df.drop_duplicates(
        subset=["trade_date"]
    ).sort_values("trade_date")

    print(f"[IndexCalendar] 数据来源：{provider.provider_name}")
    print(f"[IndexCalendar] 获取日期数量：{len(df)}")
    print(
        f"[IndexCalendar] 数据覆盖："
        f"{df['trade_date'].min().date()} - "
        f"{df['trade_date'].max().date()}"
    )

    return df.reset_index(drop=True), provider.provider_name

# ============================================================
# 6. 对比并补齐缺失日期
# ============================================================


def insert_missing_dates(
    con,
    database_dates,
    source_dates,
    source_name
):
    """
    只向数据库插入缺失日期。

    不删除、不覆盖任何已有记录。
    """

    missing_dates = sorted(
        source_dates - database_dates
    )

    if not missing_dates:
        print("\n[IndexCalendar] 没有需要补齐的日期。")
        return 0

    records = [
        (
            day.date(),
            source_name
        )
        for day in missing_dates
    ]

    con.executemany(
        """
        INSERT INTO trading_calendar (
            trade_date,
            source
        )
        VALUES (?, ?)
        ON CONFLICT (trade_date) DO NOTHING
        """,
        records
    )

    print(
        f"\n[IndexCalendar] 发现缺失日期："
        f"{len(missing_dates)}"
    )

    print(
        f"[IndexCalendar] 已尝试补入："
        f"{len(records)}"
    )

    return len(records)


# ============================================================
# 7. 补齐后验证
# ============================================================

def verify_calendar(
    con,
    start_date,
    end_date,
    source_dates
):
    """
    对比数据库与外部数据源，并验证研究区间边界覆盖。

    source_dates 必须保留查询缓冲区内的完整外部日期集合，
    不能预先裁剪到研究区间，否则无法判断区间边界是否被覆盖。

    边界语义：
    - 起点覆盖：数据源至少包含一个 < start_date 的交易日，
      且至少包含一个 >= start_date 的交易日。
    - 终点覆盖：数据源至少包含一个 <= end_date 的交易日，
      且至少包含一个 > end_date 的交易日。
    因此研究起止日为周末/节假日时，不要求交易日恰好落在边界日；
    但若外部数据源从研究区间内部才开始，仍会判定覆盖不足。
    """

    start_date = normalize_date(start_date)
    end_date = normalize_date(end_date)

    normalized_source_dates = {
        normalize_date(day) for day in source_dates
    }

    if not normalized_source_dates:
        raise ValueError("外部交易日历为空，无法验证覆盖范围。")

    df = con.execute(
        """
        SELECT trade_date
        FROM trading_calendar
        WHERE trade_date BETWEEN ? AND ?
        ORDER BY trade_date
        """,
        [
            start_date.date(),
            end_date.date()
        ]
    ).fetchdf()

    database_dates = set(
        pd.to_datetime(
            df["trade_date"]
        ).dt.normalize()
    ) if not df.empty else set()

    expected_dates = {
        day for day in normalized_source_dates
        if start_date <= day <= end_date
    }

    missing_dates = expected_dates - database_dates
    extra_dates = database_dates - expected_dates

    # 必须同时有边界前后的基准交易日，才能证明外部数据源覆盖了边界。
    # 研究起点/终点落在非交易日时，允许最近交易日位于区间内部/外部。
    source_covers_start = (
        any(day < start_date for day in normalized_source_dates)
        and any(day >= start_date for day in normalized_source_dates)
    )
    source_covers_end = (
        any(day <= end_date for day in normalized_source_dates)
        and any(day > end_date for day in normalized_source_dates)
    )

    source_min = min(normalized_source_dates)
    source_max = max(normalized_source_dates)

    print("\\n" + "=" * 65)
    print("交易日历补齐验证")
    print("=" * 65)

    print(f"研究区间：{start_date.date()} - {end_date.date()}")
    print(f"数据库日期数量：{len(database_dates)}")
    print(f"外部基准日期数量：{len(expected_dates)}")
    print(f"仍然缺失：{len(missing_dates)}")
    print(f"数据库额外日期：{len(extra_dates)}")

    print(
        f"外部数据源查询覆盖："
        f"{source_min.date()} - {source_max.date()}"
    )

    if missing_dates:
        print("\\n仍然缺失的日期：")
        for day in sorted(missing_dates)[:30]:
            print(f"  {day.date()}")

    if extra_dates:
        print("\\n数据库中不属于外部基准的日期：")
        for day in sorted(extra_dates)[:30]:
            print(f"  {day.date()}")

    if not source_covers_start:
        print(
            "\\n[WARNING] 外部数据源未能在研究起点两侧提供交易日，"
            "无法确认起点覆盖。"
        )

    if not source_covers_end:
        print(
            "\\n[WARNING] 外部数据源未能在研究终点两侧提供交易日，"
            "无法确认终点覆盖。"
        )

    complete = (
        not missing_dates
        and not extra_dates
        and source_covers_start
        and source_covers_end
    )

    if complete:
        print("\\n[PASS] 数据库交易日历与外部基准完全一致。")
    else:
        print("\\n[INCOMPLETE] 交易日历尚不能确认完整。")

    print("=" * 65)

    return {
        "complete": complete,
        "database_count": len(database_dates),
        "expected_count": len(expected_dates),
        "missing_count": len(missing_dates),
        "extra_count": len(extra_dates),
        "source_covers_start": source_covers_start,
        "source_covers_end": source_covers_end,
        "source_min": source_min,
        "source_max": source_max,
        "missing_dates": sorted(missing_dates),
        "extra_dates": sorted(extra_dates),
    }


# ============================================================
# 8. 主流程
# ============================================================

def _collect_trading_calendar_unlocked(
    start_date,
    end_date
):
    """
    完整执行：

    1. 检查数据库现有日历
    2. 获取外部完整日历
    3. 比较缺失日期
    4. 补入缺失日期
    5. 验证最终完整性
    """

    started = time.perf_counter()

    start = normalize_date(start_date)
    end = normalize_date(end_date)

    if start > end:
        raise ValueError(
            "研究起始日期不能晚于结束日期。"
        )

    database_path = Path(config.DATABASE_PATH)

    if not database_path.exists():
        raise FileNotFoundError(
            f"数据库不存在：{database_path}"
        )

    print("\n" + "=" * 65)
    print("A 股交易日历维护模块")
    print("=" * 65)

    con = duckdb.connect(
        str(database_path)
    )

    try:
        # 第一步：检查数据库
        database_dates = inspect_database_calendar(
            con,
            start,
            end
        )

        # 第二步：获取带边界缓冲的外部日历。
        # 额外日期仅用于证明研究区间边界覆盖，不会写入研究区间外的数据。
        query_start = start - timedelta(
            days=CALENDAR_BOUNDARY_BUFFER_DAYS
        )
        query_end = end + timedelta(
            days=CALENDAR_BOUNDARY_BUFFER_DAYS
        )

        external_df, source_name = fetch_market_calendar(
            start_date=query_start,
            end_date=query_end
        )

        all_source_dates = set(
            external_df["trade_date"]
        )

        # 研究区间内的外部基准日期，只有这些日期会被补入数据库。
        source_dates = {
            day for day in all_source_dates
            if start <= day <= end
        }

        if not source_dates:
            raise RuntimeError(
                "外部交易日历在指定研究区间内没有任何记录。"
            )

        # 第三步：检查数据库已有日期
        missing_dates = source_dates - database_dates

        print("\n[IndexCalendar] 外部数据对比")
        print(f"数据库已有日期：{len(database_dates)}")
        print(f"外部基准日期：{len(source_dates)}")
        print(f"待补齐日期：{len(missing_dates)}")

        # 第四步：仅补齐缺失日期
        if missing_dates:
            con.execute("BEGIN TRANSACTION")

            try:
                insert_missing_dates(
                    con,
                    database_dates,
                    source_dates,
                    source_name
                )

                con.execute("COMMIT")

            except Exception:
                con.execute("ROLLBACK")
                raise

        # 第五步：验证
        result = verify_calendar(
            con,
            start,
            end,
            all_source_dates
        )

    finally:
        con.close()

    elapsed = time.perf_counter() - started

    print(f"\n总耗时：{elapsed:.2f}s")

    return result


def collect_trading_calendar(start_date, end_date):
    """Serialize calendar-table writes with every other DuckDB writer."""
    lock_path = Path(config.DATABASE_PATH).with_suffix(
        Path(config.DATABASE_PATH).suffix + ".write.lock"
    )
    with FileLock(lock_path, timeout=120.0):
        return _collect_trading_calendar_unlocked(start_date, end_date)


# ============================================================
# 9. 命令行入口
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="A股市场交易日历检查与补齐"
    )

    parser.add_argument(
        "--start",
        type=str,
        default=DEFAULT_START_DATE,
        help="研究起始日期 YYYYMMDD"
    )

    parser.add_argument(
        "--end",
        type=str,
        default=DEFAULT_END_DATE,
        help="研究结束日期 YYYYMMDD"
    )

    args = parser.parse_args()

    result = collect_trading_calendar(
        start_date=args.start,
        end_date=args.end
    )

    if not result["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
