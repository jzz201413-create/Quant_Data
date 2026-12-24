use crate::{
    error::{EngineError, Result},
    models::{normalize_adjustment, normalize_symbol},
};
use chrono::NaiveDate;
use serde::{Deserialize, Serialize};
pub const MARKET_DAILY_SCHEMA_VERSION: &str = "1.0.0";
pub const MARKET_DAILY_PRIMARY_KEY: [&str; 2] = ["symbol", "trade_date"];
pub const CANONICAL_MARKET_DAILY_COLUMNS: [&str; 13] = [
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
];
pub const SUPPORTED_ADJUSTMENTS: [&str; 3] = ["raw", "qfq", "hfq"];
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct MarketDailyBar {
    pub trade_date: NaiveDate,
    pub symbol: String,
    pub open: Option<f64>,
    pub high: Option<f64>,
    pub low: Option<f64>,
    pub close: Option<f64>,
    pub volume: Option<f64>,
    pub amount: Option<f64>,
    pub adjust: String,
    #[serde(default)]
    pub amplitude: Option<f64>,
    #[serde(default)]
    pub change_pct: Option<f64>,
    #[serde(default)]
    pub change_amount: Option<f64>,
    #[serde(default)]
    pub turnover: Option<f64>,
}
impl MarketDailyBar {
    pub fn normalize(&mut self) -> Result<()> {
        self.symbol = normalize_symbol(&self.symbol)?;
        self.adjust = normalize_adjustment(&self.adjust)?;
        Ok(())
    }
    pub fn validate(
        &mut self,
        requested_symbol: Option<&str>,
        requested_adjust: Option<&str>,
    ) -> Result<()> {
        self.normalize()?;
        if let Some(s) = requested_symbol
            && self.symbol != normalize_symbol(s)?
        {
            return Err(EngineError::ProviderContract(format!(
                "Provider returned symbol other than requested {s}"
            )));
        }
        if let Some(a) = requested_adjust
            && self.adjust != normalize_adjustment(a)?
        {
            return Err(EngineError::ProviderContract(format!(
                "Provider returned adjustment other than {a}"
            )));
        }
        for (name, v) in [
            ("open", self.open),
            ("high", self.high),
            ("low", self.low),
            ("close", self.close),
            ("volume", self.volume),
            ("amount", self.amount),
            ("amplitude", self.amplitude),
            ("change_pct", self.change_pct),
            ("change_amount", self.change_amount),
            ("turnover", self.turnover),
        ] {
            if v.is_some_and(|x| !x.is_finite()) {
                return Err(EngineError::ProviderContract(format!(
                    "{name} must be finite or null"
                )));
            }
        }
        Ok(())
    }
}
pub fn validate_market_daily(
    rows: &mut [MarketDailyBar],
    symbol: Option<&str>,
    adjust: Option<&str>,
    require_unique_key: bool,
) -> Result<()> {
    let mut seen = std::collections::HashSet::new();
    for row in rows.iter_mut() {
        row.validate(symbol, adjust)?;
        if require_unique_key && !seen.insert((row.symbol.clone(), row.trade_date)) {
            return Err(EngineError::ProviderContract(
                "duplicate market daily primary key (symbol, trade_date)".into(),
            ));
        }
    }
    rows.sort_by(|a, b| (&a.symbol, a.trade_date).cmp(&(&b.symbol, b.trade_date)));
    Ok(())
}
