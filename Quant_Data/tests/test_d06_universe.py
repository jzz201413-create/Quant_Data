from datetime import date

import pandas as pd
import pytest

from providers.exceptions import ProviderContractError, ProviderError
from providers.models import StockRecord
from providers.universe.akshare import AKShareUniverseProvider
from providers.universe.csv import CSVUniverseProvider


class FakeAKShare:
    def __init__(self, frame=None, error=None):
        self.frame = frame
        self.error = error
        self.calls = 0

    def stock_info_a_code_name(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.frame


def test_akshare_normalizes_codes_and_exchange_mapping():
    fake = FakeAKShare(pd.DataFrame({
        "code": ["600000", "000001", "300750", "688001", "430047", "830799", "920001"],
        "name": ["浦发银行", "平安银行", "宁德时代", "华兴源创", "诺思兰德", "众诚科技", "示例北交所"],
    }))
    records = AKShareUniverseProvider(fake).get_universe("current_all")

    assert all(isinstance(item, StockRecord) for item in records)
    assert {item.symbol: item.exchange for item in records} == {
        "000001": "SZSE",
        "300750": "SZSE",
        "430047": "BSE",
        "600000": "SSE",
        "688001": "SSE",
        "830799": "BSE",
        "920001": "BSE",
    }


def test_akshare_deduplicates_and_sorts_records():
    fake = FakeAKShare(pd.DataFrame({
        "code": ["600000", "600000", "000001"],
        "name": ["浦发银行", "浦发银行股份", "平安银行"],
    }))
    records = AKShareUniverseProvider(fake).get_universe("current_all")

    assert [item.symbol for item in records] == ["000001", "600000"]
    assert len(records) == 2
    assert records[1].name == "浦发银行股份"


def test_akshare_accepts_chinese_column_aliases():
    fake = FakeAKShare(pd.DataFrame({
        "代码": ["600000"],
        "名称": ["浦发银行"],
    }))
    records = AKShareUniverseProvider(fake).get_universe("current_all")
    assert records[0].symbol == "600000"


def test_akshare_filters_invalid_and_non_a_share_codes():
    fake = FakeAKShare(pd.DataFrame({
        "code": ["600000", "ABCDEF", "123456", None, "900001"],
        "name": ["有效", "非法", "不在白名单", "空值", "其他市场"],
    }))
    records = AKShareUniverseProvider(fake).get_universe("current_all")
    assert [item.symbol for item in records] == ["600000"]


def test_akshare_custom_symbols_filter():
    fake = FakeAKShare(pd.DataFrame({
        "code": ["600000", "000001", "300750"],
        "name": ["浦发银行", "平安银行", "宁德时代"],
    }))
    records = AKShareUniverseProvider(fake).get_universe(
        "current_all", custom_symbols=["sh.600000", "300750", "bad"]
    )
    assert [item.symbol for item in records] == ["300750", "600000"]


def test_akshare_rejects_historical_as_of():
    fake = FakeAKShare(pd.DataFrame({"code": ["600000"], "name": ["浦发银行"]}))
    with pytest.raises(ValueError, match="historical as_of"):
        AKShareUniverseProvider(fake).get_universe(
            "current_all", as_of=date(2020, 1, 1)
        )


def test_akshare_rejects_missing_columns():
    fake = FakeAKShare(pd.DataFrame({"ticker": ["600000"]}))
    with pytest.raises(ProviderContractError):
        AKShareUniverseProvider(fake).get_universe("current_all")


def test_akshare_rejects_empty_or_non_dataframe_result():
    with pytest.raises(ProviderError):
        AKShareUniverseProvider(FakeAKShare(pd.DataFrame())).get_universe("current_all")

    with pytest.raises(ProviderContractError):
        AKShareUniverseProvider(FakeAKShare([["600000", "浦发银行"]])).get_universe("current_all")


def test_akshare_wraps_upstream_exception():
    fake = FakeAKShare(error=RuntimeError("upstream unavailable"))
    with pytest.raises(ProviderError, match="upstream unavailable"):
        AKShareUniverseProvider(fake).get_universe("current_all")


def test_csv_provider_reads_and_normalizes_common_columns(tmp_path):
    path = tmp_path / "universe.csv"
    pd.DataFrame({
        "股票代码": ["sh.600000", "000001.0", "300750", "invalid"],
        "股票名称": ["浦发银行", "平安银行", "宁德时代", "无效"],
    }).to_csv(path, index=False, encoding="utf-8-sig")

    records = CSVUniverseProvider(path).get_universe("test")
    assert [item.symbol for item in records] == ["000001", "300750", "600000"]
    assert records[0].exchange == "SZSE"
    assert records[-1].exchange == "SSE"


def test_csv_provider_deduplicates_and_keeps_latest_name(tmp_path):
    path = tmp_path / "universe.csv"
    pd.DataFrame({
        "code": ["600000", "600000"],
        "name": ["旧名称", "新名称"],
    }).to_csv(path, index=False, encoding="utf-8-sig")

    records = CSVUniverseProvider(path).get_universe("test")
    assert len(records) == 1
    assert records[0].name == "新名称"


def test_csv_provider_custom_symbols_filter(tmp_path):
    path = tmp_path / "universe.csv"
    pd.DataFrame({
        "code": ["600000", "000001", "300750"],
        "name": ["浦发银行", "平安银行", "宁德时代"],
    }).to_csv(path, index=False, encoding="utf-8-sig")

    records = CSVUniverseProvider(path).get_universe(
        "test", custom_symbols=["000001", "300750"]
    )
    assert [item.symbol for item in records] == ["000001", "300750"]


def test_csv_provider_dataset_contract(tmp_path):
    path = tmp_path / "universe.csv"
    pd.DataFrame({"code": ["600000"]}).to_csv(path, index=False)

    provider = CSVUniverseProvider(path, dataset="watchlist")
    with pytest.raises(ValueError, match="does not match configured dataset"):
        provider.get_universe("another_dataset")


def test_csv_provider_rejects_missing_code_column(tmp_path):
    path = tmp_path / "universe.csv"
    pd.DataFrame({"ticker": ["600000"]}).to_csv(path, index=False)

    with pytest.raises(ProviderContractError):
        CSVUniverseProvider(path).get_universe("test")


def test_csv_provider_rejects_missing_file(tmp_path):
    provider = CSVUniverseProvider(tmp_path / "missing.csv")
    with pytest.raises(ProviderError, match="does not exist"):
        provider.get_universe("test")


def test_csv_provider_snapshot_intervals_and_as_of(tmp_path):
    path = tmp_path / "snapshots.csv"
    pd.DataFrame({
        "code": ["600000", "600000", "000001"],
        "name": ["浦发银行", "浦发银行", "平安银行"],
        "queryDate": ["2024-01-01", "2024-01-08", "2024-01-08"],
    }).to_csv(path, index=False, encoding="utf-8-sig")

    provider = CSVUniverseProvider(path)
    records = provider.get_universe("historical", as_of=date(2024, 1, 5))
    assert [item.symbol for item in records] == ["600000"]
    assert records[0].extra["universe_mode"] == "historical"
    assert records[0].extra["membership_intervals"][0]["start_date"] == "2024-01-01"


def test_csv_provider_rejects_empty_result_after_custom_filter(tmp_path):
    path = tmp_path / "universe.csv"
    pd.DataFrame({"code": ["600000"], "name": ["浦发银行"]}).to_csv(path, index=False)

    with pytest.raises(ProviderError, match="resolved to zero"):
        CSVUniverseProvider(path).get_universe("test", custom_symbols=["000001"])
