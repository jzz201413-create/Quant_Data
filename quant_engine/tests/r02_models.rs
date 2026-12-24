use chrono::NaiveDate;
use quant_engine::models::{
    CANONICAL_MARKET_DAILY_COLUMNS, MARKET_DAILY_PRIMARY_KEY, MARKET_DAILY_SCHEMA_VERSION,
    MarketDailyBar, normalize_adjustment, normalize_symbol, validate_market_daily,
};

fn bar(symbol: &str, date: &str) -> MarketDailyBar {
    MarketDailyBar {
        trade_date: NaiveDate::parse_from_str(date, "%Y-%m-%d").unwrap(),
        symbol: symbol.to_string(),
        open: Some(10.0),
        high: Some(11.0),
        low: Some(9.0),
        close: Some(10.5),
        volume: Some(1000.0),
        amount: Some(10500.0),
        adjust: "QFQ".to_string(),
        amplitude: None,
        change_pct: Some(5.0),
        change_amount: Some(0.5),
        turnover: None,
    }
}

#[test]
fn security_symbol_and_adjustment_normalization_are_canonical() {
    assert_eq!(normalize_symbol(" 1 ").unwrap(), "000001");
    assert_eq!(normalize_symbol("600000.0").unwrap(), "600000");
    assert_eq!(normalize_adjustment("BFQ").unwrap(), "raw");
    assert_eq!(normalize_adjustment(" QFQ ").unwrap(), "qfq");
    assert_eq!(normalize_adjustment("HFQ").unwrap(), "hfq");
    assert!(normalize_symbol("SH600000").is_err());
    assert!(normalize_adjustment("split-adjusted").is_err());
}

#[test]
fn market_daily_contract_exposes_schema_and_primary_key() {
    assert_eq!(MARKET_DAILY_SCHEMA_VERSION, "1.0.0");
    assert_eq!(MARKET_DAILY_PRIMARY_KEY, ["symbol", "trade_date"]);
    assert_eq!(CANONICAL_MARKET_DAILY_COLUMNS.len(), 13);
    assert!(CANONICAL_MARKET_DAILY_COLUMNS.contains(&"change_pct"));
}

#[test]
fn market_rows_are_normalized_validated_and_sorted() {
    let mut rows = vec![bar("600001", "2024-01-03"), bar("1", "2024-01-02")];

    validate_market_daily(&mut rows, None, Some("qfq"), true).unwrap();

    assert_eq!(rows[0].symbol, "000001");
    assert_eq!(rows[1].symbol, "600001");
    assert!(rows.iter().all(|row| row.adjust == "qfq"));
}

#[test]
fn market_validation_rejects_wrong_request_and_duplicate_keys() {
    let mut wrong_symbol = vec![bar("600001", "2024-01-02")];
    assert!(validate_market_daily(&mut wrong_symbol, Some("600000"), None, true).is_err());

    let mut duplicates = vec![bar("600000", "2024-01-02"), bar("600000", "2024-01-02")];
    assert!(validate_market_daily(&mut duplicates, None, None, true).is_err());
}

#[test]
fn market_validation_rejects_non_finite_numeric_values() {
    let mut rows = vec![bar("600000", "2024-01-02")];
    rows[0].close = Some(f64::NAN);
    assert!(validate_market_daily(&mut rows, None, None, true).is_err());
}
