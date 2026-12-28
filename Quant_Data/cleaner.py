
"""
AShare_Quant - Market Data Cleaner

对 Raw、QFQ、HFQ Parquet 数据进行清洗。

特点：
1. 不覆盖原始数据。
2. 异常记录写入 Quarantine。
3. 清洗结果写入 Cleaned。
4. 支持 Pipeline 临时目录。
5. 显示逐文件进度、清洗统计和耗时。
"""

import argparse
import shutil
import time

from pathlib import Path

import duckdb
import pandas as pd

import config
from quant_engine_bridge import inspect_market_batch


# ============================================================
# 1. 基础配置
# ============================================================

ROOT = Path(__file__).resolve().parent

DATASETS = {
    "Raw": Path(config.RAW_DATA_DIR),
    "QFQ": Path(config.QFQ_DATA_DIR),
    "HFQ": Path(config.HFQ_DATA_DIR)
}

CLEAN_ROOT = ROOT / "Data" / "Cleaned"
QUARANTINE_ROOT = ROOT / "Data" / "Quarantine"

REPORT_DIR = Path(config.REPORT_DIR)

REQUIRED_COLUMNS = {
    "trade_date",
    "symbol",
    "open",
    "high",
    "low",
    "close"
}

PRICE_COLUMNS = [
    "open",
    "high",
    "low",
    "close"
]


# ============================================================
# 2. 股票元数据
# ============================================================

def load_metadata():
    """读取股票上市和退市日期。"""

    db_path = Path(config.DATABASE_PATH)

    if not db_path.exists():

        print(
            "[Cleaner] 警告：数据库不存在，"
            "跳过生命周期检查。",
            flush=True
        )

        return {}

    con = duckdb.connect(
        str(db_path),
        read_only=True
    )

    try:

        df = con.execute(
            """
            SELECT symbol, list_date, delist_date
            FROM stock_basic
            """
        ).fetchdf()

    finally:
        con.close()

    metadata = {}

    for _, row in df.iterrows():

        symbol = str(
            row["symbol"]
        ).zfill(6)

        metadata[symbol] = {
            "list_date": pd.to_datetime(
                row["list_date"],
                errors="coerce"
            ),

            "delist_date": pd.to_datetime(
                row["delist_date"],
                errors="coerce"
            )
        }

    return metadata


# ============================================================
# 3. 输出目录
# ============================================================

def get_output_dirs(
    layer,
    clean_root=None,
    quarantine_root=None,
    source_dir=None
):
    """保留原始数据目录的层级结构。"""

    source = Path(
        source_dir or DATASETS[layer]
    )

    try:

        relative = source.relative_to(
            ROOT / "Data"
        )

    except ValueError:

        relative = Path(source.name)

    return (
        Path(clean_root or CLEAN_ROOT) / relative,
        Path(quarantine_root or QUARANTINE_ROOT) / relative
    )


# ============================================================
# 4. 安全保存
# ============================================================

def atomic_save(df, path):
    """使用临时文件安全写入 Parquet。"""

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp = path.with_name(
        path.stem + ".tmp.parquet"
    )

    try:

        df.to_parquet(
            temp,
            index=False,
            compression="snappy"
        )

        temp.replace(path)

    finally:

        if temp.exists():
            temp.unlink()


# ============================================================
# 5. 问题记录
# ============================================================

def add_issue(
    issues,
    layer,
    symbol,
    category,
    count,
    detail=""
):
    issues.append({
        "dataset": layer,
        "symbol": symbol,
        "category": category,
        "count": int(count),
        "detail": str(detail)
    })


# ============================================================
# 6. 单文件清洗
# ============================================================

def clean_file(
    file_path,
    layer,
    metadata,
    price_jump_threshold,
    issues,
    clean_root=None,
    quarantine_root=None,
    source_dir=None,
    profile=None,
    source_frame=None
):
    """清洗单只股票的数据，并可选记录分阶段耗时。

    source_frame 是批处理调用方刚读取的原始数据，交由本函数原地处理。
    不传入时保持原来的独立文件读取方式。
    """

    symbol = file_path.stem.zfill(6)

    clean_dir, quarantine_dir = get_output_dirs(
        layer,
        clean_root,
        quarantine_root,
        source_dir
    )

    quarantine_parts = []

    # Stage-level profiling. Values are accumulated across files.
    profile = profile if profile is not None else {}
    def record_stage(name, started_at):
        profile[name] = profile.get(name, 0.0) + (
            time.perf_counter() - started_at
        )

    # --------------------------------------------------------
    # 读取数据
    # --------------------------------------------------------

    try:

        if source_frame is None:
            stage_started = time.perf_counter()
            df = pd.read_parquet(file_path)
            record_stage("parquet_read_inside_clean_file", stage_started)
        else:
            df = source_frame

    except Exception as exc:

        add_issue(
            issues,
            layer,
            symbol,
            "unreadable_file",
            1,
            str(exc)
        )

        quarantine_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        shutil.copy2(
            file_path,
            quarantine_dir / (
                file_path.stem + ".unreadable.parquet"
            )
        )

        return None

    # --------------------------------------------------------
    # 必需字段
    # --------------------------------------------------------

    missing = REQUIRED_COLUMNS - set(df.columns)

    if missing:

        add_issue(
            issues,
            layer,
            symbol,
            "missing_columns",
            len(missing),
            ", ".join(sorted(missing))
        )

        quarantine_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        shutil.copy2(
            file_path,
            quarantine_dir / file_path.name
        )

        return None

    # --------------------------------------------------------
    # 股票代码一致性
    # --------------------------------------------------------

    df["symbol"] = (
        df["symbol"]
        .astype(str)
        .str.zfill(6)
    )

    mismatch = (
        df["symbol"] != symbol
    )

    if mismatch.any():

        add_issue(
            issues,
            layer,
            symbol,
            "file_symbol_mismatch",
            mismatch.sum()
        )

        quarantine_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        shutil.copy2(
            file_path,
            quarantine_dir / file_path.name
        )

        return None

    # --------------------------------------------------------
    # 隔离函数
    # --------------------------------------------------------

    def isolate(mask, category, detail=""):

        nonlocal df
        stage_started = time.perf_counter()

        mask = mask.fillna(False)

        if not mask.any():
            return

        count = int(mask.sum())

        part = df.loc[mask].copy()

        part["_cleaner_reason"] = category

        quarantine_parts.append(part)

        add_issue(
            issues,
            layer,
            symbol,
            category,
            count,
            detail
        )

        df = df.loc[~mask].copy()
        record_stage("pandas_isolation_and_copy", stage_started)

    # --------------------------------------------------------
    # 1. 日期检查
    # --------------------------------------------------------

    df["trade_date"] = pd.to_datetime(
        df["trade_date"],
        errors="coerce"
    ).dt.normalize()

    isolate(
        df["trade_date"].isna(),
        "invalid_trade_date"
    )

    # --------------------------------------------------------
    # 2. 价格数值检查
    # --------------------------------------------------------

    stage_started = time.perf_counter()
    for column in PRICE_COLUMNS:

        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )
    record_stage("pandas_numeric_conversion", stage_started)

    # One batch call computes all row-local predicates. Keep every mask
    # indexed to the original frame because isolate() progressively shrinks df.
    stage_started = time.perf_counter()
    market_masks = inspect_market_batch(
        df.assign(
            volume=pd.to_numeric(df["volume"], errors="coerce")
            if "volume" in df.columns else 0.0
        ),
        allow_negative=(layer == "QFQ"),
        jump_threshold=price_jump_threshold
    )
    record_stage("initial_batch_detection_and_bridge", stage_started)
    original_index = df.index
    invalid_numeric = pd.Series(
        market_masks["invalid_numeric"], index=original_index
    )
    zero_price = pd.Series(
        market_masks["zero_price"], index=original_index
    )
    negative_price = pd.Series(
        market_masks["negative_price"], index=original_index
    )
    ohlc_invalid = pd.Series(
        market_masks["ohlc_invalid"], index=original_index
    )

    isolate(
        invalid_numeric,
        "invalid_price_value"
    )

    # --------------------------------------------------------
    # 3. 零价格
    # --------------------------------------------------------

    isolate(
        zero_price,
        "zero_price"
    )

    # --------------------------------------------------------
    # 4. 负价格
    # --------------------------------------------------------

    if layer != "QFQ":

        isolate(
            negative_price,
            "negative_price"
        )

    else:

        # Count only rows that survived the preceding numeric/zero checks,
        # matching the original sequential-cleaning behavior.
        remaining_negative = negative_price.reindex(df.index, fill_value=False)

        if remaining_negative.any():

            add_issue(
                issues,
                layer,
                symbol,
                "negative_price_preserved",
                int(remaining_negative.sum()),
                "保留 QFQ 历史复权负价"
            )

    # --------------------------------------------------------
    # 5. OHLC 逻辑检查
    # --------------------------------------------------------

    # OHLC validity is row-local, so the original batch mask remains valid.
    # reindexing inside isolate() applies it only to rows still present.
    isolate(
        ohlc_invalid,
        "ohlc_invalid"
    )

    # --------------------------------------------------------
    # 6. 完全重复记录
    # --------------------------------------------------------

    stage_started = time.perf_counter()
    exact_duplicates = df.duplicated(
        keep="first"
    )

    if exact_duplicates.any():

        count = int(
            exact_duplicates.sum()
        )

        df = df.loc[
            ~exact_duplicates
        ].copy()

        add_issue(
            issues,
            layer,
            symbol,
            "exact_duplicate_removed",
            count
        )

    # --------------------------------------------------------
    # 7. 同一交易日冲突记录
    # --------------------------------------------------------

    conflict_duplicates = df.duplicated(
        ["symbol", "trade_date"],
        keep=False
    )

    isolate(
        conflict_duplicates,
        "conflicting_duplicate"
    )
    record_stage("pandas_duplicate_detection", stage_started)

    # --------------------------------------------------------
    # 8. 上市和退市生命周期
    # --------------------------------------------------------

    stage_started = time.perf_counter()
    info = metadata.get(symbol)

    if info is not None:

        list_date = info["list_date"]
        delist_date = info["delist_date"]

        if pd.notna(list_date):

            isolate(
                df["trade_date"] < list_date,
                "before_listing"
            )

        if pd.notna(delist_date):

            isolate(
                df["trade_date"] > delist_date,
                "after_delisting"
            )
    record_stage("lifecycle_filtering", stage_started)

    # --------------------------------------------------------
    # 9. 价格跳变只预警
    # --------------------------------------------------------

    stage_started = time.perf_counter()
    df = df.sort_values(
        "trade_date"
    )

    jump_masks = inspect_market_batch(
        df.assign(
            volume=pd.to_numeric(df["volume"], errors="coerce")
            if "volume" in df.columns else 0.0
        ),
        allow_negative=(layer == "QFQ"),
        jump_threshold=price_jump_threshold
    )
    jumps = pd.Series(jump_masks["price_jump"], index=df.index)

    if jumps.any():

        add_issue(
            issues,
            layer,
            symbol,
            "price_jump_preserved",
            jumps.sum(),
            "保留原始行情，需结合公司行为核查"
        )
    record_stage("sort_and_final_jump_detection", stage_started)

    # --------------------------------------------------------
    # 10. 保存清洗结果
    # --------------------------------------------------------

    stage_started = time.perf_counter()
    if not df.empty:

        clean_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        atomic_save(
            df,
            clean_dir / file_path.name
        )

    # --------------------------------------------------------
    # 11. 保存隔离数据
    # --------------------------------------------------------

    if quarantine_parts:

        quarantine_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        quarantine_df = pd.concat(
            quarantine_parts,
            ignore_index=True
        )

        atomic_save(
            quarantine_df,
            quarantine_dir / file_path.name
        )
    record_stage("parquet_output_write", stage_started)

    return df


# ============================================================
# 7. Validator 报告读取
# ============================================================

def read_validator_report(report_path=None):
    """读取指定的 Validator 报告。"""

    report = Path(
        report_path
        or REPORT_DIR / "validator_issues.csv"
    )

    if not report.exists():

        print(
            f"[Cleaner] 未找到 Validator 报告：{report}",
            flush=True
        )

        return {}

    df = pd.read_csv(report)

    if df.empty:
        return {}

    return (
        df.groupby("dataset")["category"]
        .apply(
            lambda x: sorted(
                set(x.dropna())
            )
        )
        .to_dict()
    )


# ============================================================
# 8. 清洗主流程
# ============================================================

def run_cleaner(
    layers=None,
    price_jump_threshold=0.50,
    data_dirs=None,
    clean_root=None,
    quarantine_root=None,
    report_dir=None,
    validator_report=None
):
    """执行清洗并实时输出进度。"""

    started = time.perf_counter()

    metadata = load_metadata()

    validator_categories = read_validator_report(
        validator_report
    )

    datasets = data_dirs or DATASETS

    clean_root = Path(
        clean_root or CLEAN_ROOT
    )

    quarantine_root = Path(
        quarantine_root or QUARANTINE_ROOT
    )

    report_dir = Path(
        report_dir or REPORT_DIR
    )

    issues = []
    summary = []
    profile_totals = {}
    profile_by_layer = {}

    layers = layers or list(datasets.keys())

    print("\n" + "=" * 68)
    print("Cleaner 数据清洗启动")
    print("=" * 68)

    # --------------------------------------------------------
    # 按数据层清洗
    # --------------------------------------------------------

    for layer in layers:

        layer_started = time.perf_counter()

        source_dir = Path(
            datasets[layer]
        )

        print(
            f"\n========== 清洗 {layer} ==========",
            flush=True
        )

        files = sorted(
            source_dir.glob("*.parquet")
        )

        if not files:

            print(
                "[Cleaner] 没有找到 Parquet 文件。",
                flush=True
            )

            continue

        total = len(files)

        total_rows = 0
        cleaned_rows = 0

        failed_files = 0
        cleaned_files = 0
        layer_profile = {}

        print(
            f"[Cleaner] 待处理文件：{total}",
            flush=True
        )

        print(
            "[Cleaner] Validator 问题类别：",
            validator_categories.get(
                layer,
                "无报告"
            ),
            flush=True
        )

        # ----------------------------------------------------
        # 逐文件清洗
        # ----------------------------------------------------

        for index, file_path in enumerate(
            files,
            1
        ):

            file_started = time.perf_counter()
            source_frame = None

            symbol = file_path.stem

            print(
                f"\n[Cleaner {index}/{total}] "
                f"正在处理 {symbol}",
                flush=True
            )

            try:

                stage_started = time.perf_counter()
                # Read each Parquet input once. Reuse the same frame for
                # source-row accounting and cleaning to avoid decoding the
                # same data twice, especially costly on VM disks.
                source_frame = pd.read_parquet(file_path)
                source_rows = len(source_frame)
                layer_profile["parquet_read_shared"] = (
                    layer_profile.get("parquet_read_shared", 0.0)
                    + time.perf_counter() - stage_started
                )

                total_rows += source_rows

                file_profile = {}
                df = clean_file(
                    file_path,
                    layer,
                    metadata,
                    price_jump_threshold,
                    issues,
                    clean_root,
                    quarantine_root,
                    source_dir,
                    file_profile,
                    source_frame=source_frame
                )

                for stage_name, elapsed in file_profile.items():
                    layer_profile[stage_name] = (
                        layer_profile.get(stage_name, 0.0) + elapsed
                    )

                if df is None:

                    failed_files += 1

                    print(
                        "  整个文件被拒绝或无法读取。",
                        flush=True
                    )

                else:

                    cleaned_files += 1

                    cleaned_rows += len(df)

                    removed_rows = max(
                        total_rows - cleaned_rows,
                        0
                    )

                    print(
                        f"  保留记录：{len(df)} | "
                        f"累计隔离/拒绝：{removed_rows}",
                        flush=True
                    )

            except Exception as exc:

                failed_files += 1

                add_issue(
                    issues,
                    layer,
                    symbol,
                    "cleaning_exception",
                    1,
                    str(exc)
                )

                print(
                    f"  清洗异常：{exc}",
                    flush=True
                )

            finally:
                source_frame = None

            file_elapsed = (
                time.perf_counter() - file_started
            )

            layer_elapsed = (
                time.perf_counter() - layer_started
            )

            print(
                f"  文件耗时：{file_elapsed:.2f}s | "
                f"总进度：{index}/{total} | "
                f"成功：{cleaned_files} | "
                f"失败：{failed_files} | "
                f"累计耗时：{layer_elapsed:.1f}s",
                flush=True
            )

        # ----------------------------------------------------
        # 单层汇总
        # ----------------------------------------------------

        quarantined_rows = max(
            total_rows - cleaned_rows,
            0
        )

        profile_by_layer[layer] = layer_profile
        for stage_name, elapsed in layer_profile.items():
            profile_totals[stage_name] = (
                profile_totals.get(stage_name, 0.0) + elapsed
            )

        summary.append({
            "dataset": layer,
            "files": total,
            "cleaned_files": cleaned_files,
            "failed_files": failed_files,
            "source_rows": total_rows,
            "cleaned_rows": cleaned_rows,
            "quarantined_or_rejected_rows": quarantined_rows,
            "elapsed_seconds": round(
                time.perf_counter() - layer_started,
                2
            )
        })

    # ========================================================
    # 9. 输出报告
    # ========================================================

    report_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    summary_df = pd.DataFrame(
        summary
    )

    issues_df = pd.DataFrame(
        issues,
        columns=[
            "dataset",
            "symbol",
            "category",
            "count",
            "detail"
        ]
    )

    summary_df.to_csv(
        report_dir / "cleaner_summary.csv",
        index=False,
        encoding="utf-8-sig"
    )

    issues_df.to_csv(
        report_dir / "cleaner_issues.csv",
        index=False,
        encoding="utf-8-sig"
    )

    profile_rows = []
    for layer, stages in profile_by_layer.items():
        for stage_name, elapsed_stage in stages.items():
            profile_rows.append({
                "dataset": layer,
                "stage": stage_name,
                "elapsed_seconds": round(elapsed_stage, 6)
            })

    profile_df = pd.DataFrame(
        profile_rows,
        columns=["dataset", "stage", "elapsed_seconds"]
    )
    profile_df.to_csv(
        report_dir / "cleaner_profile.csv",
        index=False,
        encoding="utf-8-sig"
    )

    elapsed = time.perf_counter() - started

    # ========================================================
    # 10. 最终统计
    # ========================================================

    print("\n" + "=" * 68)
    print("Cleaner 清洗完成")
    print("=" * 68)

    if not summary_df.empty:

        print(
            summary_df.to_string(index=False)
        )

    if not issues_df.empty:

        print("\n问题分类统计：")

        print(
            issues_df.groupby(
                "category"
            )["count"].sum().to_string()
        )

    print(f"\n总耗时：{elapsed:.2f}s")

    print(f"清洗数据：{clean_root}")
    print(f"隔离数据：{quarantine_root}")
    print(f"审计报告：{report_dir}")

    print("=" * 68)

    return summary_df, issues_df


# ============================================================
# 11. 命令行入口
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="A股行情数据清洗器"
    )

    parser.add_argument(
        "--layers",
        nargs="+",
        choices=["Raw", "QFQ", "HFQ"],
        default=["Raw", "QFQ", "HFQ"]
    )

    parser.add_argument(
        "--price-jump-threshold",
        type=float,
        default=0.50
    )

    args = parser.parse_args()

    if args.price_jump_threshold <= 0:

        raise ValueError(
            "价格跳变阈值必须大于零"
        )

    run_cleaner(
        layers=args.layers,
        price_jump_threshold=args.price_jump_threshold
    )


if __name__ == "__main__":
    main()
