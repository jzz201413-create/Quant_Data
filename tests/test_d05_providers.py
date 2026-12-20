from datetime import date
from pathlib import Path

import pandas as pd

from providers import (
    AKShareMarketProvider,
    CSVUniverseProvider,
    DEFAULT_REGISTRY,
    create_provider,
)


class FakeAKShare:
    """模拟 AKShare 腾讯历史行情接口。"""

    def __init__(self):
        self.calls = []

    def stock_zh_a_hist_tx(self, **kwargs):
        self.calls.append(kwargs)
        return pd.DataFrame(
            {
                "date": ["2024-01-02", "2024-01-03"],
                "open": [10.0, 11.0],
                "close": [10.5, 11.5],
                "high": [11.0, 12.0],
                "low": [9.8, 10.8],
                "volume": [1000.0, 1200.0],
                "turnover": [0.002, 0.003],
                "amount": [10000.0, 13000.0],
            }
        )


def test_akshare_mapping_and_contract():
    fake = FakeAKShare()
    provider = AKShareMarketProvider(akshare_module=fake)

    frame = provider.fetch_daily(
        "sz.000001",
        date(2024, 1, 2),
        date(2024, 1, 3),
        "raw",
    )

    assert list(frame.columns) == [
        "trade_date",
        "symbol",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "amount",
        "adjust",
        "amplitude",
        "change_pct",
        "change_amount",
        "turnover",
    ]
    assert frame["symbol"].tolist() == ["000001", "000001"]
    assert frame["adjust"].tolist() == ["raw", "raw"]
    assert frame["trade_date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2024-01-02",
        "2024-01-03",
    ]
    assert frame["close"].tolist() == [10.5, 11.5]
    assert fake.calls[0]["symbol"] == "sz000001"
    assert fake.calls[0]["adjust"] == ""
    assert fake.calls[0]["start_date"] == "20240102"
    assert fake.calls[0]["end_date"] == "20240103"


def test_adjustment_translation():
    fake = FakeAKShare()
    provider = AKShareMarketProvider(akshare_module=fake)

    provider.fetch_daily(
        "000001",
        date(2024, 1, 2),
        date(2024, 1, 3),
        "qfq",
    )

    assert fake.calls[0]["adjust"] == "qfq"


def test_csv_historical_hs300(tmp_path: Path):
    path = tmp_path / "universe.csv"
    pd.DataFrame(
        {
            "code": ["000001", "600000", "000001"],
            "code_name": ["平安银行", "浦发银行", "平安银行A"],
            "queryDate": ["2024-01-01", "2024-01-01", "2024-01-08"],
        }
    ).to_csv(path, index=False, encoding="utf-8-sig")

    provider = CSVUniverseProvider(path, dataset="historical_hs300")
    records = provider.get_universe("historical_hs300")

    assert [record.symbol for record in records] == ["000001", "600000"]
    assert next(record for record in records if record.symbol == "000001").name == "平安银行A"
    assert next(record for record in records if record.symbol == "000001").exchange == "SZSE"


def test_builtin_registry_registration():
    assert DEFAULT_REGISTRY.get("market", "akshare") is AKShareMarketProvider
    assert DEFAULT_REGISTRY.get("universe", "csv") is CSVUniverseProvider


def test_factory_creates_csv_provider_from_settings(tmp_path: Path):
    from types import SimpleNamespace

    csv_path = tmp_path / "symbols.csv"
    pd.DataFrame(
        {"code": ["000001"], "code_name": ["平安银行"]}
    ).to_csv(csv_path, index=False)

    settings = SimpleNamespace(
        sources=SimpleNamespace(
            market=SimpleNamespace(
                provider="akshare",
                options={"api": "stock_zh_a_hist_tx"},
            ),
            universe=SimpleNamespace(
                provider="csv",
                options={"path": str(csv_path), "dataset": "my_universe"},
            ),
        )
    )

    provider = create_provider("universe", settings=settings)
    result = provider.get_universe("my_universe")

    assert len(result) == 1
    assert result[0].symbol == "000001"
