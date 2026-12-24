from datetime import date
from providers import create_provider

# 真实 AKShare 行情测试
market = create_provider("market")

for adjustment in ["raw", "qfq", "hfq"]:
    df = market.fetch_daily(
        symbol="000001",
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 31),
        adjustment=adjustment,
    )

    print(f"\n{adjustment.upper()} 行情")
    print(df.head())
    print("数据条数：", len(df))

# 真实 CSV 股票池测试
universe = create_provider("universe")
stocks = universe.get_universe("historical_hs300")

print("\n股票池数量：", len(stocks))
print("前五只股票：", stocks[:5])
