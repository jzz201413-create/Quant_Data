use chrono::NaiveDate;
use quant_engine::{
    config::AppConfig,
    error::Result,
    models::{MarketDailyBar, StockMetadata, StockRecord},
    providers::{
        CalendarProvider, MarketDataProvider, MetadataProvider, UniverseProvider,
        factory::{create_all_providers, create_provider},
        registry::{ProviderCategory, ProviderInstance, ProviderRegistry},
    },
};

struct MockMarket;
impl MarketDataProvider for MockMarket {
    fn provider_name(&self) -> &'static str {
        "akshare"
    }
    fn fetch_daily(
        &self,
        _: &str,
        _: NaiveDate,
        _: NaiveDate,
        _: &str,
    ) -> Result<Vec<MarketDailyBar>> {
        Ok(Vec::new())
    }
}
struct MockUniverse;
impl UniverseProvider for MockUniverse {
    fn provider_name(&self) -> &'static str {
        "akshare"
    }
    fn get_universe(
        &self,
        _: &str,
        _: Option<NaiveDate>,
        _: Option<&[String]>,
    ) -> Result<Vec<StockRecord>> {
        Ok(Vec::new())
    }
}
struct MockCalendar;
impl CalendarProvider for MockCalendar {
    fn provider_name(&self) -> &'static str {
        "akshare"
    }
    fn get_trade_dates(&self, _: NaiveDate, _: NaiveDate, _: &str) -> Result<Vec<NaiveDate>> {
        Ok(Vec::new())
    }
}
struct MockMetadata;
impl MetadataProvider for MockMetadata {
    fn provider_name(&self) -> &'static str {
        "akshare"
    }
    fn get_stock_metadata(&self, _: Option<&[String]>) -> Result<Vec<StockMetadata>> {
        Ok(Vec::new())
    }
}

fn registry_with_all_providers() -> ProviderRegistry {
    let mut registry = ProviderRegistry::new();
    registry
        .register(ProviderCategory::Market, "akshare", false, || {
            Ok(ProviderInstance::Market(std::sync::Arc::new(MockMarket)))
        })
        .unwrap();
    registry
        .register(ProviderCategory::Universe, "akshare", false, || {
            Ok(ProviderInstance::Universe(std::sync::Arc::new(
                MockUniverse,
            )))
        })
        .unwrap();
    registry
        .register(ProviderCategory::Calendar, "akshare", false, || {
            Ok(ProviderInstance::Calendar(std::sync::Arc::new(
                MockCalendar,
            )))
        })
        .unwrap();
    registry
        .register(ProviderCategory::Metadata, "akshare", false, || {
            Ok(ProviderInstance::Metadata(std::sync::Arc::new(
                MockMetadata,
            )))
        })
        .unwrap();
    registry
}

#[test]
fn factory_creates_provider_selected_by_configured_category() {
    let dir = tempfile::tempdir().unwrap();
    let missing_config = dir.path().join("missing-config.toml");
    let config = AppConfig::load(Some(&missing_config)).unwrap();
    let registry = registry_with_all_providers();

    let provider = create_provider(&config, ProviderCategory::Market, &registry).unwrap();
    assert!(matches!(provider, ProviderInstance::Market(_)));
}

#[test]
fn factory_creates_all_four_provider_categories_and_fails_on_missing_registration() {
    let dir = tempfile::tempdir().unwrap();
    let missing_config = dir.path().join("missing-config.toml");
    let config = AppConfig::load(Some(&missing_config)).unwrap();
    let registry = registry_with_all_providers();

    let providers = create_all_providers(&config, &registry).unwrap();
    assert_eq!(providers.len(), 4);
    assert!(matches!(&providers[0].1, ProviderInstance::Market(_)));
    assert!(matches!(&providers[1].1, ProviderInstance::Universe(_)));
    assert!(matches!(&providers[2].1, ProviderInstance::Calendar(_)));
    assert!(matches!(&providers[3].1, ProviderInstance::Metadata(_)));

    let empty_registry = ProviderRegistry::new();
    assert!(create_provider(&config, ProviderCategory::Market, &empty_registry).is_err());
}
