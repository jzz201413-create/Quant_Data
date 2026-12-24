"""
D05.6 Provider Integration Tests

INT-01: Global Provider Creation
INT-02: Config and Registry Consistency
INT-03: Actual Provider Data Integration
"""

from providers.exceptions import (
    ProviderNotFoundError,
    ProviderContractError,
)
from providers import create_provider
from datetime import date
from types import SimpleNamespace
import pandas as pd
import pytest

from config import load_settings
from providers import DEFAULT_REGISTRY, create_all_providers

from providers.market.akshare import AKShareMarketProvider
from providers.universe.csv import CSVUniverseProvider
from providers.calendar.akshare import AKShareCalendarProvider
from providers.metadata.akshare import AKShareMetadataProvider


EXPECTED_PROVIDERS = {
    "market": "akshare",
    "universe": "akshare",
    "calendar": "akshare",
    "metadata": "akshare",
}


# ============================================================
# Fake AKShare
# ============================================================

class FakeAKShare:
    """Unified mock AKShare module for integration testing."""

    # Market
    @staticmethod
    def stock_zh_a_hist_tx(**kwargs):
        return pd.DataFrame({
            "date": ["2026-12-01", "2026-12-02"],
            "open": [10.0, 10.2],
            "close": [10.1, 10.3],
            "high": [10.2, 10.4],
            "low": [9.9, 10.1],
            "volume": [100000, 120000],
            "amount": [1000000, 1200000],
        })

    # Calendar
    @staticmethod
    def calendar_trade_date_hist_sina():
        return pd.DataFrame({
            "trade_date": [
                "2026-12-01",
                "2026-12-02",
                "2026-12-02",
                "2026-12-03",

            ]
        })

    # Metadata: Shanghai current
    @staticmethod
    def stock_info_sh_name_code():
        return pd.DataFrame({
            "证券代码": ["600000"],
            "证券简称": ["浦发银行"],
            "上市日期": ["1999-11-10"],
        })

    # Metadata: Shenzhen current
    @staticmethod
    def stock_info_sz_name_code():
        return pd.DataFrame({
            "A股代码": ["000001"],
            "A股简称": ["平安银行"],
            "A股上市日期": ["1991-04-03"],
        })

    # Metadata: Shanghai delisted
    @staticmethod
    def stock_info_sh_delist():
        return pd.DataFrame({
            "公司代码": ["600002"],
            "公司简称": ["退市测试SH"],
            "上市日期": ["2000-01-01"],
        })

    # Metadata: Shenzhen delisted
    @staticmethod
    def stock_info_sz_delist():
        return pd.DataFrame({
            "证券代码": ["000002"],
            "证券简称": ["退市测试SZ"],
            "上市日期": ["1991-01-01"],
            "终止上市日期": ["2020-01-01"],
        })


# ============================================================
# INT-01: Global Provider Creation
# ============================================================

def test_create_all_providers():

    providers = create_all_providers()

    assert set(providers.keys()) == set(EXPECTED_PROVIDERS.keys())

    for category, provider_name in EXPECTED_PROVIDERS.items():
        provider = providers[category]

        assert provider is not None
        assert provider.provider_name == provider_name


# ============================================================
# INT-02: Config and Registry Consistency
# ============================================================

def test_config_registry_consistency():

    settings = load_settings()

    for category, expected_name in EXPECTED_PROVIDERS.items():

        source_config = getattr(settings.sources, category)

        configured_provider = source_config.provider

        assert configured_provider == expected_name

        registered_providers = DEFAULT_REGISTRY.list()

        assert category in registered_providers

        assert configured_provider in registered_providers[category]


def test_all_required_provider_categories_registered():

    registered_categories = DEFAULT_REGISTRY.list()

    for category in EXPECTED_PROVIDERS:
        assert category in registered_categories


# ============================================================
# INT-03: Market Provider Integration
# ============================================================

def test_market_provider_integration():

    provider = AKShareMarketProvider(
        akshare_module=FakeAKShare()
    )

    result = provider.fetch_daily(
        symbol="600000",
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 2),
        adjustment="raw",
    )

    assert isinstance(result, pd.DataFrame)
    assert len(result) == 2

    required_columns = {
        "trade_date",
        "symbol",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "amount",
        "adjust",
    }

    assert required_columns.issubset(result.columns)

    assert set(result["symbol"]) == {"600000"}
    assert set(result["adjust"]) == {"raw"}

    assert result["trade_date"].is_monotonic_increasing


# ============================================================
# INT-03: Universe Provider Integration
# ============================================================

def test_universe_provider_integration(tmp_path):

    csv_path = tmp_path / "test_universe.csv"

    test_data = pd.DataFrame({
        "symbol": ["600000", "000001", "600000"],
        "name": ["浦发银行", "平安银行", "浦发银行"],
    })

    test_data.to_csv(
        csv_path,
        index=False,
        encoding="utf-8-sig",
    )

    provider = CSVUniverseProvider(
        path=csv_path,
        dataset="test_universe",
    )

    result = provider.get_universe("test_universe")

    assert isinstance(result, list)
    assert len(result) == 2

    symbols = [item.symbol for item in result]

    assert symbols == ["000001", "600000"]

    for item in result:
        assert item.name
        assert item.exchange in {"SSE", "SZSE", "BSE", "UNKNOWN"}


# ============================================================
# INT-03: Calendar Provider Integration
# ============================================================

def test_calendar_provider_integration():

    provider = AKShareCalendarProvider(
        akshare_module=FakeAKShare()
    )

    result = provider.get_trade_dates(
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 3),
    )

    assert isinstance(result, list)

    assert result == [
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
    ]

    assert result == sorted(result)
    assert len(result) == len(set(result))

    assert provider.is_trade_day(date(2026, 12, 1))
    assert not provider.is_trade_day(date(2026, 12, 5))


# ============================================================
# INT-03: Metadata Provider Integration
# ============================================================

def test_metadata_provider_integration():

    provider = AKShareMetadataProvider(
        akshare_module=FakeAKShare()
    )

    result = provider.get_stock_metadata()

    assert isinstance(result, list)
    assert len(result) == 4

    symbols = [item.symbol for item in result]

    assert symbols == sorted(symbols)
    assert len(symbols) == len(set(symbols))

    metadata = {
        item.symbol: item
        for item in result
    }

    assert metadata["600000"].name == "浦发银行"
    assert metadata["000001"].name == "平安银行"

    assert metadata["000002"].delist_date == date(2020, 1, 1)

    assert metadata["600002"].exchange == "SH"
    assert metadata["000002"].exchange == "SZ"
# ============================================================
# INT-04: Independent Provider Creation
# ============================================================


@pytest.mark.parametrize(
    "category, expected_name",
    [
        ("market", "akshare"),
        ("universe", "akshare"),
        ("calendar", "akshare"),
        ("metadata", "akshare"),
    ],
)
def test_independent_provider_creation(category, expected_name):
    """Each provider should be independently creatable."""

    provider = create_provider(category)

    assert provider is not None
    assert provider.provider_name == expected_name
# ============================================================
# INT-05: Exception Propagation
# ============================================================


def test_unregistered_provider_error():
    """Factory should raise an error for an unregistered provider."""

    settings = SimpleNamespace(
        sources=SimpleNamespace(
            calendar=SimpleNamespace(
                provider="nonexistent",
                options={},
            )
        )
    )

    with pytest.raises(ProviderNotFoundError):
        create_provider("calendar", settings=settings)


def test_calendar_invalid_data_error():
    """Calendar provider should reject invalid date data."""

    class InvalidCalendarAKShare:
        @staticmethod
        def calendar_trade_date_hist_sina():
            return pd.DataFrame({
                "wrong_column": ["2026-12-01", "2026-12-02"]
            })

    provider = AKShareCalendarProvider(
        akshare_module=InvalidCalendarAKShare()
    )

    with pytest.raises(ProviderContractError):
        provider.get_trade_dates(
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 2),
        )


def test_csv_universe_provider_can_be_created(tmp_path):
    source = tmp_path / "stocks.csv"

    pd.DataFrame({
        "code": ["600000", "000001"],
        "name": ["浦发银行", "平安银行"],
    }).to_csv(source, index=False)

    provider = CSVUniverseProvider(path=source)

    assert provider.provider_name == "csv"

    records = provider.get_universe("test_csv")

    assert len(records) == 2
    assert {record.symbol for record in records} == {
        "600000",
        "000001",
    }
