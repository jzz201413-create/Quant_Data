use crate::error::{EngineError, Result};
use chrono::NaiveDate;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct StockRecord {
    pub symbol: String,
    #[serde(default)]
    pub name: String,
    #[serde(default = "unknown")]
    pub exchange: String,
    #[serde(default)]
    pub extra: BTreeMap<String, Value>,
}

fn unknown() -> String {
    "UNKNOWN".into()
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct StockMetadata {
    pub symbol: String,
    #[serde(default)]
    pub name: String,
    pub list_date: Option<NaiveDate>,
    pub delist_date: Option<NaiveDate>,
    #[serde(default = "unknown")]
    pub exchange: String,
}

pub fn normalize_symbol(value: &str) -> Result<String> {
    let text = value.trim();
    if text.is_empty() || ["nan", "none", "null"].contains(&text.to_ascii_lowercase().as_str()) {
        return Err(EngineError::ProviderContract(format!(
            "Invalid canonical security symbol: {value:?}."
        )));
    }
    let text = text.strip_suffix(".0").unwrap_or(text);
    if text.len() > 6 || !text.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(EngineError::ProviderContract(format!(
            "Invalid canonical security symbol: {value:?}."
        )));
    }
    Ok(format!("{text:0>6}"))
}

pub fn normalize_adjustment(value: &str) -> Result<String> {
    match value.trim().to_ascii_lowercase().as_str() {
        "" | "raw" | "bfq" | "none" | "unadjusted" => Ok("raw".into()),
        "qfq" => Ok("qfq".into()),
        "hfq" => Ok("hfq".into()),
        _ => Err(EngineError::ProviderContract(format!(
            "Unsupported adjustment {value:?}; expected raw, qfq, hfq."
        ))),
    }
}

impl StockRecord {
    pub fn normalize(&mut self) -> Result<()> {
        self.symbol = normalize_symbol(&self.symbol)?;
        Ok(())
    }

    pub fn validate(&mut self) -> Result<()> {
        self.normalize()
    }
}

impl StockMetadata {
    pub fn normalize(&mut self) -> Result<()> {
        self.symbol = normalize_symbol(&self.symbol)?;
        Ok(())
    }

    pub fn validate(&mut self) -> Result<()> {
        self.normalize()?;
        if let (Some(listed), Some(delisted)) = (self.list_date, self.delist_date)
            && delisted < listed
        {
            return Err(EngineError::ProviderContract(format!(
                "delist_date precedes list_date for security {}",
                self.symbol
            )));
        }
        Ok(())
    }
}

#[cfg(test)]
mod hardening_tests {
    use super::*;

    #[test]
    fn stock_record_normalizes_symbol() {
        let mut record = StockRecord {
            symbol: "1".into(),
            name: "Ping An Bank".into(),
            exchange: "SZ".into(),
            extra: BTreeMap::new(),
        };
        record.validate().unwrap();
        assert_eq!(record.symbol, "000001");
    }

    #[test]
    fn stock_metadata_rejects_delist_before_listing() {
        let mut metadata = StockMetadata {
            symbol: "000001".into(),
            name: "Example".into(),
            list_date: Some(NaiveDate::from_ymd_opt(2000, 1, 1).unwrap()),
            delist_date: Some(NaiveDate::from_ymd_opt(1999, 12, 31).unwrap()),
            exchange: "SZ".into(),
        };
        assert!(metadata.validate().is_err());
    }
}
