
"""
AShare_Quant - Universe Manager

职责：
1. 获取当前全市场 A 股股票池
2. 从项目根目录 CSV 文件读取股票池
3. 接收用户自定义股票池
4. 统一股票代码、名称和交易所字段

统一输出格式：
[
    {
        "symbol": "600000",
        "name": "浦发银行",
        "exchange": "SSE"
    }
]

本模块不负责行情采集，也不修改原始行情数据。
"""

from pathlib import Path
import re

import pandas as pd

from config import PROJECT_ROOT, DEFAULT_UNIVERSE, UNIVERSE_OPTIONS
from providers.factory import create_provider
from providers.universe.csv import CSVUniverseProvider


# ============================================================
# 1. 股票代码标准化
# ============================================================

def normalize_symbol(value):
    """
    将不同来源的股票代码统一为六位数字。

    支持：
        600000
        sh.600000
        sz.000001
        bj.920001
        600000.0

    无法识别时返回 None。
    """

    if pd.isna(value):
        return None

    code = str(value).strip().lower()

    code = re.sub(r"^(sh|sz|bj)\.", "", code)

    if code.endswith(".0"):
        code = code[:-2]

    if not re.fullmatch(r"\d{6}", code):
        return None

    return code


def get_exchange(symbol):
    """根据股票代码识别交易所。"""

    if symbol.startswith(("6",)):
        return "SSE"

    if symbol.startswith(("0", "3")):
        return "SZSE"

    if symbol.startswith(("4", "8", "92")):
        return "BSE"

    return "UNKNOWN"


def make_stock(symbol, name=""):
    """构造统一股票记录。"""

    return {
        "symbol": symbol,
        "name": str(name).strip() if name else "",
        "exchange": get_exchange(symbol),
    }


def deduplicate_stocks(stocks):
    result = {}

    for stock in stocks:
        symbol = normalize_symbol(stock.get("symbol"))
        if symbol is None:
            continue

        name = stock.get("name", "")
        name = "" if pd.isna(name) else str(name).strip()

        if symbol not in result:
            # 保留原始记录中的扩展元数据
            result[symbol] = {
                **stock,
                "symbol": symbol,
                "name": name,
                "exchange": get_exchange(symbol),
            }
        else:
            # 后续重复记录只补充缺失名称，不覆盖已有元数据
            if name and not result[symbol]["name"]:
                result[symbol]["name"] = name

    return sorted(result.values(), key=lambda x: x["symbol"])


# ============================================================
# 2. 当前全市场 A 股
# ============================================================

def get_current_all():
    """通过配置的 UniverseProvider 获取当前全市场 A 股。"""
    print("正在通过 UniverseProvider 获取当前 A 股股票列表...")
    provider = create_provider("universe")
    records = provider.get_universe("current_all")

    stocks = [
        {
            "symbol": record.symbol,
            "name": record.name,
            "exchange": record.exchange,
            **record.extra,
        }
        for record in records
    ]
    stocks = deduplicate_stocks(stocks)

    if not stocks:
        raise RuntimeError("当前 A 股股票池为空。")

    print(f"当前 A 股股票数量：{len(stocks)}")
    return stocks


# ============================================================
# 3. 从项目根目录 CSV 文件读取股票池
# ============================================================

def get_csv_universe_interactive():
    """
    扫描项目根目录下的 CSV 文件，让用户选择一个文件作为股票池。

    CSV 至少需要包含一个可识别的股票代码列；
    股票名称列为可选。
    """

    project_dir = Path(PROJECT_ROOT)

    csv_files = sorted(
        path for path in project_dir.glob("*.csv")
        if path.is_file()
    )

    if not csv_files:
        raise FileNotFoundError(
            f"项目根目录中没有找到 CSV 文件：{project_dir}"
        )

    print("\n项目根目录中发现以下 CSV 文件：")

    for index, path in enumerate(csv_files, start=1):
        print(f"{index}. {path.name}")

    while True:

        choice = input(
            f"\n请选择 CSV 文件（1-{len(csv_files)}，输入 0 返回）："
        ).strip()

        if choice == "0":
            return None

        if (
            not choice.isdigit()
            or not (1 <= int(choice) <= len(csv_files))
        ):
            print("输入无效，请输入列表中的编号。")
            continue

        selected_file = csv_files[int(choice) - 1]
        break

    provider = CSVUniverseProvider(path=selected_file)
    records = provider.get_universe(selected_file.stem)

    stocks = [
        {
            "symbol": record.symbol,
            "name": record.name,
            "exchange": record.exchange,
            **record.extra,
        }
        for record in records
    ]
    stocks = deduplicate_stocks(stocks)

    print(f"\\n已选择：{selected_file.name}")
    print(f"有效股票数量：{len(stocks)}")
    return stocks


# ============================================================
# 4. 自定义股票池
# ============================================================

def get_custom_universe(symbols):
    """
    接收自定义股票代码。

    示例：
        ["600519", "000001", "300750"]

    也支持：
        ["sh.600000", "sz.000001"]
    """

    if not symbols:
        raise ValueError("自定义股票池不能为空。")

    stocks = []

    for value in symbols:

        symbol = normalize_symbol(value)

        if symbol is None:
            print(f"[忽略] 无效股票代码：{value}")
            continue

        stocks.append(
            make_stock(symbol)
        )

    stocks = deduplicate_stocks(stocks)

    if not stocks:
        raise ValueError("没有有效的自定义股票代码。")

    print(f"自定义股票池：{len(stocks)} 只")

    return stocks


# ============================================================
# 5. 统一股票池接口
# ============================================================

def get_universe(
    mode=None,
    custom_symbols=None,
):
    """
    获取指定股票池。

    mode:
        current_all
        custom

    custom_symbols:
        自定义股票代码列表。
    """
    if mode is None:
        mode = DEFAULT_UNIVERSE

    if mode == "current_all":
        stocks = get_current_all()
    elif mode == "custom":
        stocks = get_custom_universe(custom_symbols)
    else:
        raise ValueError(f"不支持的股票池模式：{mode}")

    print("\\n========== 股票池生成完成 ==========")
    print(f"股票池类型：{mode}")
    print(f"股票数量：{len(stocks)}")
    return stocks


# ============================================================
# 6. 交互式股票池选择
# ============================================================

def select_universe_interactive():
    """
    通过终端让用户选择股票池。

    1 = 当前全市场 A 股
    2 = 从项目根目录选择 CSV 股票池
    3 = 自定义股票池
    """

    print("\n" + "=" * 55)
    print("AShare_Quant - 股票池选择")
    print("=" * 55)

    print("1. 当前全市场 A 股")
    print("2. 从当前项目文件夹选择 CSV 股票池")
    print("3. 自定义股票池")

    while True:

        choice = input(
            "\n请选择股票池（1/2/3）："
        ).strip()

        if choice == "1":

            return get_universe("current_all")

        elif choice == "2":

            stocks = get_csv_universe_interactive()

            if stocks is not None:
                return stocks

            print("已取消 CSV 选择，返回股票池菜单。")

        elif choice == "3":

            raw = input(
                "请输入股票代码，多个代码用逗号分隔：\n"
            )

            symbols = re.split(
                r"[,，;\s]+",
                raw.strip()
            )

            return get_universe(
                "custom",
                custom_symbols=symbols,
            )

        else:

            print("输入无效，请输入 1、2 或 3。")


# ============================================================
# 7. 独立测试入口
# ============================================================

if __name__ == "__main__":

    stocks = select_universe_interactive()

    print("\n前 10 只股票：")

    for stock in stocks[:10]:
        print(stock)

    print("\n股票池总数：", len(stocks))
