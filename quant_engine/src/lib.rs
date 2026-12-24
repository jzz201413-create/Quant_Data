pub mod config;
pub mod error;
pub mod models;
pub mod processing;
pub mod providers;

// Existing PyO3 exports are retained during the staged migration.
use crate::processing::market::{inspect_market_batch, sort_date_indices};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyString;
fn normalize_symbol_inner(value: &str) -> Result<String, String> {
    let mut text = value.trim().to_string();
    if text.is_empty() || matches!(text.to_ascii_lowercase().as_str(), "nan" | "none" | "null") {
        return Err(format!("Invalid canonical security symbol: {value:?}."));
    }
    if let Some(s) = text.strip_suffix(".0") {
        text = s.to_string()
    }
    if text.len() > 6 || !text.bytes().all(|b| b.is_ascii_digit()) {
        return Err(format!("Invalid canonical security symbol: {value:?}."));
    }
    Ok(format!("{text:0>6}"))
}
fn normalize_adjustment_inner(value: &str) -> Result<String, String> {
    match value.trim().to_ascii_lowercase().as_str() {
        "" | "raw" | "bfq" | "none" | "unadjusted" => Ok("raw".into()),
        "qfq" => Ok("qfq".into()),
        "hfq" => Ok("hfq".into()),
        _ => Err(format!(
            "Unsupported adjustment {value:?}; expected one of raw, qfq, hfq."
        )),
    }
}
fn instrument_inner(value: &str) -> Result<String, String> {
    let text = value.trim();
    let code = if text.len() < 6 {
        format!("{text:0>6}")
    } else {
        text.to_string()
    };
    if code.len() != 6 || !code.bytes().all(|b| b.is_ascii_digit()) {
        return Err(format!("Invalid A-share symbol: {value:?}"));
    }
    let ex = match code.as_bytes()[0] {
        b'6' | b'9' => "sh",
        b'0' | b'2' | b'3' => "sz",
        b'4' | b'8' => "bj",
        _ => return Err(format!("Cannot infer exchange from A-share symbol: {code}")),
    };
    Ok(format!("{ex}{code}"))
}
fn calculate_returns_inner(p: &[f64]) -> Result<Vec<f64>, String> {
    if p.len() < 2 {
        return Err("At least two prices are required.".into());
    }
    if p.iter().any(|x| !x.is_finite() || *x <= 0.) {
        return Err("Prices must be finite and strictly positive.".into());
    }
    Ok(p.windows(2).map(|w| w[1] / w[0] - 1.).collect())
}
fn pystr(v: &Bound<'_, PyAny>) -> PyResult<String> {
    v.str()?.extract()
}
#[pyfunction]
fn normalize_symbol(value: &Bound<'_, PyAny>) -> PyResult<String> {
    normalize_symbol_inner(&pystr(value)?).map_err(PyValueError::new_err)
}
#[pyfunction]
fn normalize_adjustment(value: &Bound<'_, PyAny>) -> PyResult<String> {
    if value.is_none() {
        return Err(PyValueError::new_err("Adjustment value cannot be null."));
    }
    if !value.is_instance_of::<PyString>()
        && let Ok(n) = value.extract::<f64>()
        && n.is_nan()
    {
        return Err(PyValueError::new_err("Adjustment value cannot be null."));
    }
    normalize_adjustment_inner(&pystr(value)?).map_err(PyValueError::new_err)
}
#[pyfunction]
fn to_qlib_instrument(value: &Bound<'_, PyAny>) -> PyResult<String> {
    instrument_inner(&pystr(value)?).map_err(PyRuntimeError::new_err)
}
#[pyfunction]
fn calculate_returns(prices: Vec<f64>) -> PyResult<Vec<f64>> {
    calculate_returns_inner(&prices).map_err(PyValueError::new_err)
}
#[pymodule]
fn quant_engine(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(normalize_symbol, m)?)?;
    m.add_function(wrap_pyfunction!(normalize_adjustment, m)?)?;
    m.add_function(wrap_pyfunction!(to_qlib_instrument, m)?)?;
    m.add_function(wrap_pyfunction!(calculate_returns, m)?)?;
    m.add_function(wrap_pyfunction!(inspect_market_batch, m)?)?;
    m.add_function(wrap_pyfunction!(sort_date_indices, m)?)?;
    Ok(())
}
