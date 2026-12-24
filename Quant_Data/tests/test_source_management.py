from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from providers.base import MarketDataProvider
from providers.registry import ProviderRegistry
from source_management import (
    DataSourceManager,
    SourceCredentialError,
    SourceInUseError,
    SourceNotFoundError,
)


class FakeMarketProvider(MarketDataProvider):
    provider_name = "fake"

    def __init__(self, token: str | None = None, endpoint: str = "https://example.invalid"):
        self.token = token
        self.endpoint = endpoint

    def fetch_daily(self, symbol, start_date, end_date, adjustment="raw"):
        raise NotImplementedError


@pytest.fixture
def manager(tmp_path):
    registry = ProviderRegistry()
    registry.register("market", "fake", FakeMarketProvider)
    return DataSourceManager(tmp_path / "Config" / "sources.json", registry=registry, bootstrap=False)


def test_create_list_get_and_delete_source(manager):
    created = manager.create_source(
        source_id="market-test", name="Test Market", category="market", provider="fake",
        options={"endpoint": "https://example.invalid"},
    )
    assert created["source_id"] == "market-test"
    assert manager.get_source("market-test")["provider"] == "fake"
    assert manager.list_sources(category="market")[0]["name"] == "Test Market"
    manager.delete_source("market-test")
    with pytest.raises(SourceNotFoundError):
        manager.get_source("market-test")


def test_default_source_is_unique_per_category(manager):
    manager.create_source(source_id="market-one", name="One", category="market", provider="fake", is_default=True)
    manager.create_source(source_id="market-two", name="Two", category="market", provider="fake", is_default=True)
    sources = manager.list_sources(category="market")
    assert [x["source_id"] for x in sources if x["is_default"]] == ["market-two"]
    manager.set_default("market-one")
    assert manager.get_default_source("market")["source_id"] == "market-one"


def test_cannot_delete_default_without_explicit_override(manager):
    manager.create_source(source_id="market-one", name="One", category="market", provider="fake", is_default=True)
    with pytest.raises(SourceInUseError):
        manager.delete_source("market-one")
    manager.delete_source("market-one", allow_default=True)


def test_provider_catalog_reflects_registered_adapters(manager):
    catalog = manager.list_provider_catalog()
    assert catalog == [{
        "category": "market", "provider": "fake",
        "implementation": f"{FakeMarketProvider.__module__}.FakeMarketProvider",
        "description": "", "supports_live_probe": False, "availability": "REGISTERED",
    }]


def test_create_provider_resolves_credentials_from_environment(manager, monkeypatch, tmp_path):
    monkeypatch.setenv("QD_TEST_TOKEN", "secret-value")
    manager.create_source(
        source_id="market-token", name="Token source", category="market", provider="fake",
        options={"endpoint": "https://example.invalid"}, credential_env={"token": "QD_TEST_TOKEN"},
    )
    provider = manager.create_provider("market-token")
    assert provider.token == "secret-value"
    stored = (tmp_path / "Config" / "sources.json").read_text(encoding="utf-8")
    assert "secret-value" not in stored
    assert "QD_TEST_TOKEN" in stored


def test_missing_credential_is_reported(manager, monkeypatch):
    monkeypatch.delenv("QD_MISSING_TOKEN", raising=False)
    manager.create_source(
        source_id="market-token", name="Token source", category="market", provider="fake",
        credential_env={"token": "QD_MISSING_TOKEN"},
    )
    with pytest.raises(SourceCredentialError):
        manager.create_provider("market-token")
    assert manager.test_source("market-token")["status"] == "FAILED"


def test_test_source_does_not_claim_live_connectivity(manager):
    manager.create_source(source_id="market-test", name="Test", category="market", provider="fake")
    result = manager.test_source("market-test")
    assert result["status"] == "INITIALIZED"
    assert result["live_probe_performed"] is False


def test_disabled_source_cannot_be_default_or_instantiated(manager):
    manager.create_source(source_id="market-off", name="Off", category="market", provider="fake", enabled=False)
    with pytest.raises(ValueError):
        manager.set_default("market-off")
    with pytest.raises(Exception):
        manager.create_provider("market-off")


def test_update_validates_fields_and_changes_policy(manager):
    manager.create_source(source_id="market-one", name="One", category="market", provider="fake")
    updated = manager.update_source("market-one", name="Renamed", runtime={"timeout_seconds": 12, "max_retries": 2})
    assert updated["name"] == "Renamed"
    assert updated["runtime"]["timeout_seconds"] == 12
    with pytest.raises(ValueError):
        manager.update_source("market-one", unknown_field=True)


def test_source_export_import_round_trip(manager, tmp_path):
    manager.create_source(
        source_id="market-one", name="One", category="market", provider="fake",
        credential_env={"token": "QD_TOKEN"}, options={"endpoint": "https://example.invalid"},
    )
    exported = manager.export_configuration()
    other = DataSourceManager(tmp_path / "other.json", registry=manager.registry, bootstrap=False)
    result = other.import_configuration(exported)
    assert result == {"imported": 1, "skipped": 0}
    assert other.get_source("market-one")["credential_env"] == {"token": "QD_TOKEN"}
    assert other.import_configuration(exported) == {"imported": 0, "skipped": 1}


def test_invalid_source_definition_is_rejected(manager):
    with pytest.raises(ValueError):
        manager.create_source(source_id="x", name="Bad", category="market", provider="fake")
    with pytest.raises(Exception):
        manager.create_source(source_id="market-bad", name="Bad", category="macro", provider="fake")
    with pytest.raises(Exception):
        manager.create_source(source_id="market-unknown", name="Bad", category="market", provider="missing")


def test_store_updates_are_not_lost_between_threads(manager):
    def add(index):
        manager.create_source(
            source_id=f"market-{index:03d}", name=f"Market {index}",
            category="market", provider="fake",
        )
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(add, range(30)))
    assert len(manager.list_sources()) == 30


def test_bootstrap_imports_legacy_settings_once(tmp_path):
    from types import SimpleNamespace
    settings = SimpleNamespace(sources=SimpleNamespace(
        market=SimpleNamespace(provider="fake", options={"endpoint": "x"}),
        universe=None, calendar=None, metadata=None,
    ))
    registry = ProviderRegistry()
    registry.register("market", "fake", FakeMarketProvider)
    manager = DataSourceManager(tmp_path / "sources.json", registry=registry, settings=settings)
    assert manager.get_default_source("market")["source_id"] == "legacy-market-fake"
    # A later settings change must not overwrite an existing user-managed store.
    settings.sources.market = SimpleNamespace(provider="other", options={})
    manager2 = DataSourceManager(tmp_path / "sources.json", registry=registry, settings=settings)
    assert manager2.get_default_source("market")["provider"] == "fake"


def test_runtime_policy_rejects_invalid_values(manager):
    with pytest.raises(ValueError):
        manager.create_source(
            source_id="market-bad", name="Bad", category="market", provider="fake",
            runtime={"timeout_seconds": 0},
        )


def test_plain_text_secrets_are_rejected(manager):
    with pytest.raises(ValueError, match="credential_env"):
        manager.create_source(
            source_id="market-secret", name="Secret", category="market", provider="fake",
            options={"token": "do-not-persist"},
        )


def test_managed_default_is_used_by_legacy_provider_factory(tmp_path, monkeypatch):
    import config
    from providers.factory import create_provider
    from providers.market.akshare import AKShareMarketProvider
    from providers.registry import DEFAULT_REGISTRY

    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    store = tmp_path / "Config" / "data_sources.json"
    manager = DataSourceManager(store, registry=DEFAULT_REGISTRY, bootstrap=False)
    manager.create_source(
        source_id="market-akshare-main", name="Managed AKShare", category="market",
        provider="akshare", options={"api": "stock_zh_a_hist_tx", "period": "daily"},
        is_default=True,
    )
    provider = create_provider("market")
    assert isinstance(provider, AKShareMarketProvider)
    assert provider.api == "stock_zh_a_hist_tx"


def test_legacy_bootstrap_never_persists_plaintext_secret(tmp_path):
    from types import SimpleNamespace
    settings = SimpleNamespace(sources=SimpleNamespace(
        market=SimpleNamespace(provider="fake", options={"token": "top-secret", "endpoint": "https://example.invalid"}),
        universe=None, calendar=None, metadata=None,
    ))
    registry = ProviderRegistry()
    registry.register("market", "fake", FakeMarketProvider)
    store = tmp_path / "sources.json"
    manager = DataSourceManager(store, registry=registry, settings=settings)
    source = manager.get_default_source("market")
    persisted = store.read_text(encoding="utf-8")
    assert "top-secret" not in persisted
    assert source["credential_env"]["token"] == "QUANT_DATA_MARKET_FAKE_TOKEN"
    assert "endpoint" in source["options"]


def test_akshare_probe_reports_local_availability_not_network(monkeypatch):
    from types import SimpleNamespace
    from providers.market.akshare import AKShareMarketProvider

    provider = AKShareMarketProvider(akshare_module=SimpleNamespace(stock_zh_a_hist_tx=lambda **kwargs: None))
    result = provider.test_connection()
    assert result["ok"] is True
    assert result["live_probe_performed"] is False
    assert "remote connectivity was not tested" in result["message"]
