use crate::{
    error::Result,
    models::{MarketDailyBar, StockMetadata, StockRecord},
};
use chrono::NaiveDate;
pub trait MarketDataProvider: Send + Sync {
    fn provider_name(&self) -> &'static str;
    fn fetch_daily(
        &self,
        symbol: &str,
        start_date: NaiveDate,
        end_date: NaiveDate,
        adjustment: &str,
    ) -> Result<Vec<MarketDailyBar>>;
}
pub trait UniverseProvider: Send + Sync {
    fn provider_name(&self) -> &'static str;
    fn get_universe(
        &self,
        universe_name: &str,
        as_of: Option<NaiveDate>,
        custom_symbols: Option<&[String]>,
    ) -> Result<Vec<StockRecord>>;
}
pub trait CalendarProvider: Send + Sync {
    fn provider_name(&self) -> &'static str;
    fn get_trade_dates(
        &self,
        start_date: NaiveDate,
        end_date: NaiveDate,
        exchange: &str,
    ) -> Result<Vec<NaiveDate>>;
    fn is_trade_day(&self, value: NaiveDate, exchange: &str) -> Result<bool> {
        Ok(self
            .get_trade_dates(value, value, exchange)?
            .contains(&value))
    }
}
pub trait MetadataProvider: Send + Sync {
    fn provider_name(&self) -> &'static str;
    fn get_stock_metadata(&self, symbols: Option<&[String]>) -> Result<Vec<StockMetadata>>;
}
