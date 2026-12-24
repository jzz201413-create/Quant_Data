use chrono::NaiveDate;
use quant_engine::models::{MarketDailyBar, StockRecord};
use quant_engine::{
    error::Result,
    providers::{
        CalendarProvider, MarketDataProvider, UniverseProvider,
        registry::{ProviderCategory, ProviderInstance, ProviderRegistry},
    },
};

struct MockMarket;
impl MarketDataProvider for MockMarket {
    fn provider_name(&self) -> &'static str {
        "mock"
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
        "mock-universe"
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
        "mock-calendar"
    }
    fn get_trade_dates(&self, _: NaiveDate, _: NaiveDate, _: &str) -> Result<Vec<NaiveDate>> {
        Ok(Vec::new())
    }
}

#[test]
fn registry_registers_and_creates_provider_case_insensitively() {
    let mut registry = ProviderRegistry::new();
    registry
        .register(ProviderCategory::Market, "  Mock  ", false, || {
            Ok(ProviderInstance::Market(std::sync::Arc::new(MockMarket)))
        })
        .unwrap();

    let instance = registry.create(ProviderCategory::Market, "mock").unwrap();
    assert!(matches!(instance, ProviderInstance::Market(_)));
}

#[test]
fn registry_rejects_duplicate_registration_unless_replacement_is_requested() {
    let mut registry = ProviderRegistry::new();
    registry
        .register(ProviderCategory::Market, "mock", false, || {
            Ok(ProviderInstance::Market(std::sync::Arc::new(MockMarket)))
        })
        .unwrap();

    assert!(
        registry
            .register(ProviderCategory::Market, "MOCK", false, || {
                Ok(ProviderInstance::Market(std::sync::Arc::new(MockMarket)))
            })
            .is_err()
    );

    assert!(
        registry
            .register(ProviderCategory::Market, "mock", true, || {
                Ok(ProviderInstance::Market(std::sync::Arc::new(MockMarket)))
            })
            .is_ok()
    );
}

#[test]
fn registry_rejects_category_type_mismatch_and_reports_missing_provider() {
    let mut registry = ProviderRegistry::new();
    registry
        .register(ProviderCategory::Market, "wrong", false, || {
            Ok(ProviderInstance::Universe(std::sync::Arc::new(
                MockUniverse,
            )))
        })
        .unwrap();

    assert!(registry.create(ProviderCategory::Market, "wrong").is_err());
    assert!(
        registry
            .create(ProviderCategory::Calendar, "missing")
            .is_err()
    );
}

#[test]
fn registry_lists_providers_by_category() {
    let mut registry = ProviderRegistry::new();
    registry
        .register(ProviderCategory::Market, "alpha", false, || {
            Ok(ProviderInstance::Market(std::sync::Arc::new(MockMarket)))
        })
        .unwrap();
    registry
        .register(ProviderCategory::Calendar, "beta", false, || {
            Ok(ProviderInstance::Calendar(std::sync::Arc::new(
                MockCalendar,
            )))
        })
        .unwrap();

    let all = registry.list(None);
    assert_eq!(all.get("market").unwrap(), &vec!["alpha".to_string()]);
    assert_eq!(all.get("calendar").unwrap(), &vec!["beta".to_string()]);
    assert_eq!(registry.list(Some(ProviderCategory::Market)).len(), 1);
}
