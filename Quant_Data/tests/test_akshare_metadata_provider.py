from datetime import date

import pandas as pd

from providers import (
    AKShareMetadataProvider,
    DEFAULT_REGISTRY,
)


class FakeAKShare:

    def stock_info_sh_name_code(self):
        return pd.DataFrame({
            "证券代码": ["600000", "600004"],
            "证券简称": ["浦发银行", "白云机场"],
            "上市日期": ["1999-11-10", "2003-04-28"],
        })

    def stock_info_sz_name_code(self):
        return pd.DataFrame({
            "A股代码": ["000001", "000002"],
            "A股简称": ["平安银行", "万 科Ａ"],
            "A股上市日期": [
                "1991-04-03",
                "1991-01-29",
            ],
        })

    def stock_info_sh_delist(self):
        return pd.DataFrame({
            "公司代码": ["600001"],
            "公司简称": ["邯郸钢铁"],
            "上市日期": ["1998-01-22"],
            "暂停上市日期": ["2009-12-29"],
        })

    def stock_info_sz_delist(self):
        return pd.DataFrame({
            "证券代码": ["000003"],
            "证券简称": ["PT金田Ａ"],
            "上市日期": ["1991-01-14"],
            "终止上市日期": ["2002-06-14"],
        })


def create_provider():

    return AKShareMetadataProvider(
        akshare_module=FakeAKShare()
    )


def test_current_metadata_mapping():

    provider = create_provider()

    records = provider.get_stock_metadata()

    record = next(
        item for item in records
        if item.symbol == "000001"
    )

    assert record.name == "平安银行"
    assert record.exchange == "SZ"
    assert record.list_date == date(1991, 4, 3)
    assert record.delist_date is None


def test_sh_delist_date_is_not_misused():

    provider = create_provider()

    records = provider.get_stock_metadata()

    record = next(
        item for item in records
        if item.symbol == "600001"
    )

    assert record.list_date == date(1998, 1, 22)

    # 暂停上市日期不能被误认为终止上市日期。
    assert record.delist_date is None


def test_sz_confirmed_delist_date():

    provider = create_provider()

    records = provider.get_stock_metadata()

    record = next(
        item for item in records
        if item.symbol == "000003"
    )

    assert record.delist_date == date(2002, 6, 14)


def test_symbol_normalization():

    provider = create_provider()

    records = provider.get_stock_metadata()

    record = next(
        item for item in records
        if item.symbol == "000002"
    )

    assert record.symbol == "000002"
    assert record.name == "万科Ａ"


def test_symbol_filtering():

    provider = create_provider()

    records = provider.get_stock_metadata(
        symbols=["000001", "600000"]
    )

    assert len(records) == 2

    assert {
        item.symbol for item in records
    } == {"000001", "600000"}


def test_unknown_symbol_returns_empty():

    provider = create_provider()

    records = provider.get_stock_metadata(
        symbols=["999999"]
    )

    assert records == []


def test_duplicate_records_are_merged():

    provider = create_provider()

    records = provider.get_stock_metadata()

    symbols = [
        item.symbol for item in records
    ]

    assert len(symbols) == len(set(symbols))


def test_builtin_registry_registration():

    assert (
        DEFAULT_REGISTRY.get("metadata", "akshare")
        is AKShareMetadataProvider
    )


def test_all_records_have_valid_exchange():

    provider = create_provider()

    records = provider.get_stock_metadata()

    assert all(
        item.exchange in {"SH", "SZ"}
        for item in records
    )
