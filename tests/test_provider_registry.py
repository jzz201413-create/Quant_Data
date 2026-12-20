from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from providers.base import (
    CalendarProvider,
    MarketDataProvider,
    MetadataProvider,
    UniverseProvider,
)
from providers.exceptions import (
    ProviderContractError,
    ProviderNotFoundError,
)
from providers.factory import create_all_providers, create_provider
from providers.registry import ProviderRegistry


class DummyMarket(MarketDataProvider):
    provider_name = "dummy_market"

    def __init__(self, endpoint="local"):
        self.endpoint = endpoint

    def fetch_daily(self, symbol, start_date, end_date, adjustment="raw"):
        return pd.DataFrame()


class DummyUniverse(UniverseProvider):
    provider_name = "dummy_universe"

    def get_universe(self, universe_name, *, as_of=None, custom_symbols=None):
        return []


class DummyCalendar(CalendarProvider):
    provider_name = "dummy_calendar"

    def get_trade_dates(self, start_date, end_date, exchange="SSE"):
        return []


class DummyMetadata(MetadataProvider):
    provider_name = "dummy_metadata"

    def get_stock_metadata(self, symbols=None):
        return []


def make_settings():
    return SimpleNamespace(
        sources=SimpleNamespace(
            market=SimpleNamespace(
                provider="dummy_market", options={"endpoint": "test"}
            ),
            universe=SimpleNamespace(
                provider="dummy_universe", options={}
            ),
            calendar=SimpleNamespace(
                provider="dummy_calendar", options={}
            ),
            metadata=SimpleNamespace(
                provider="dummy_metadata", options={}
            ),
        )
    )


def make_registry():
    registry = ProviderRegistry()
    registry.register("market", "dummy_market", DummyMarket)
    registry.register("universe", "dummy_universe", DummyUniverse)
    registry.register("calendar", "dummy_calendar", DummyCalendar)
    registry.register("metadata", "dummy_metadata", DummyMetadata)
    return registry


def test_register_and_get_provider():
    registry = make_registry()
    assert registry.get("market", "dummy_market") is DummyMarket


def test_reject_wrong_provider_base():
    registry = ProviderRegistry()
    with pytest.raises(ProviderContractError):
        registry.register("market", "dummy_universe", DummyUniverse)


def test_reject_provider_name_mismatch():
    registry = ProviderRegistry()

    class WrongName(DummyMarket):
        provider_name = "not_dummy_market"

    with pytest.raises(ProviderContractError):
        registry.register("market", "dummy_market", WrongName)


def test_duplicate_registration_requires_replace():
    registry = make_registry()

    class Replacement(DummyMarket):
        provider_name = "dummy_market"

    with pytest.raises(ProviderContractError):
        registry.register("market", "dummy_market", Replacement)

    registry.register("market", "dummy_market", Replacement, replace=True)
    assert registry.get("market", "dummy_market") is Replacement


def test_unknown_provider_has_clear_error():
    registry = ProviderRegistry()
    with pytest.raises(ProviderNotFoundError, match="not registered"):
        registry.get("market", "missing")


def test_factory_reads_provider_and_options_from_settings():
    instance = create_provider(
        "market", settings=make_settings(), registry=make_registry()
    )
    assert isinstance(instance, DummyMarket)
    assert instance.endpoint == "test"


def test_factory_initializes_all_four_categories():
    instances = create_all_providers(
        settings=make_settings(), registry=make_registry()
    )
    assert set(instances) == {"market", "universe", "calendar", "metadata"}
    assert isinstance(instances["market"], DummyMarket)
    assert isinstance(instances["universe"], DummyUniverse)
    assert isinstance(instances["calendar"], DummyCalendar)
    assert isinstance(instances["metadata"], DummyMetadata)


def test_invalid_category_is_rejected():
    with pytest.raises(ValueError, match="Unknown provider category"):
        create_provider(
            "prices", settings=make_settings(), registry=make_registry()
        )


def test_list_registered_providers():
    registry = make_registry()
    assert registry.list("market") == {"market": ["dummy_market"]}
    assert set(registry.list()) == {
        "market", "universe", "calendar", "metadata"
    }
