use chrono::NaiveDate;
use quant_engine::{
    error::Result,
    models::{MarketDailyBar, StockMetadata, StockRecord},
    providers::{CalendarProvider, MarketDataProvider, MetadataProvider, UniverseProvider},
};

struct MockMarket;
impl MarketDataProvider for MockMarket {
    fn provider_name(&self) -> &'static str {
        "mock-market"
    }
    fn fetch_daily(
        &self,
        _symbol: &str,
        _start_date: NaiveDate,
        _end_date: NaiveDate,
        _adjustment: &str,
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
        _universe_name: &str,
        _as_of: Option<NaiveDate>,
        _custom_symbols: Option<&[String]>,
    ) -> Result<Vec<StockRecord>> {
        Ok(Vec::new())
    }
}

struct MockCalendar;
impl CalendarProvider for MockCalendar {
    fn provider_name(&self) -> &'static str {
        "mock-calendar"
    }
    fn get_trade_dates(
        &self,
        start_date: NaiveDate,
        end_date: NaiveDate,
        _exchange: &str,
    ) -> Result<Vec<NaiveDate>> {
        let trading_day = NaiveDate::from_ymd_opt(2024, 1, 2).unwrap();
        Ok(if start_date <= trading_day && trading_day <= end_date {
            vec![trading_day]
        } else {
            Vec::new()
        })
    }
}

struct MockMetadata;
impl MetadataProvider for MockMetadata {
    fn provider_name(&self) -> &'static str {
        "mock-metadata"
    }
    fn get_stock_metadata(&self, _symbols: Option<&[String]>) -> Result<Vec<StockMetadata>> {
        Ok(Vec::new())
    }
}

#[test]
fn all_provider_traits_are_implementable_and_calendar_default_method_works() {
    let market = MockMarket;
    let universe = MockUniverse;
    let calendar = MockCalendar;
    let metadata = MockMetadata;
    let date = NaiveDate::from_ymd_opt(2024, 1, 2).unwrap();

    assert_eq!(market.provider_name(), "mock-market");
    assert!(
        market
            .fetch_daily("600000", date, date, "raw")
            .unwrap()
            .is_empty()
    );

    assert_eq!(universe.provider_name(), "mock-universe");
    assert!(
        universe
            .get_universe("all", Some(date), None)
            .unwrap()
            .is_empty()
    );

    assert_eq!(calendar.provider_name(), "mock-calendar");
    assert!(calendar.is_trade_day(date, "SSE").unwrap());
    assert!(
        !calendar
            .is_trade_day(NaiveDate::from_ymd_opt(2024, 1, 3).unwrap(), "SSE")
            .unwrap()
    );

    assert_eq!(metadata.provider_name(), "mock-metadata");
    assert!(metadata.get_stock_metadata(None).unwrap().is_empty());
}
