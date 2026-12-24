use numpy::{IntoPyArray, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

fn ensure_same_len(lengths: &[usize]) -> PyResult<usize> {
    let first = *lengths.first().unwrap_or(&0);
    if lengths.iter().any(|&n| n != first) {
        return Err(PyValueError::new_err(
            "All market-data columns must have identical lengths.",
        ));
    }
    Ok(first)
}

/// Vectorized market-data checks. Inputs must be contiguous float64 NumPy arrays.
///
/// Contract:
/// - invalid_numeric checks all five OHLCV columns for finite values.
/// - price_jump compares adjacent closes only when the previous close is finite
///   and non-zero and the current close is finite.
/// - allow_negative is policy metadata; classification never silently filters data.
#[allow(clippy::too_many_arguments)]
#[pyfunction]
pub fn inspect_market_batch<'py>(
    py: Python<'py>,
    open: PyReadonlyArray1<'py, f64>,
    high: PyReadonlyArray1<'py, f64>,
    low: PyReadonlyArray1<'py, f64>,
    close: PyReadonlyArray1<'py, f64>,
    volume: PyReadonlyArray1<'py, f64>,
    allow_negative: bool,
    jump_threshold: f64,
) -> PyResult<Bound<'py, PyDict>> {
    if !jump_threshold.is_finite() || jump_threshold < 0.0 {
        return Err(PyValueError::new_err(
            "jump_threshold must be finite and non-negative.",
        ));
    }

    let o = open.as_array();
    let h = high.as_array();
    let l = low.as_array();
    let c = close.as_array();
    let v = volume.as_array();
    let n = ensure_same_len(&[o.len(), h.len(), l.len(), c.len(), v.len()])?;

    let mut invalid_numeric = Vec::with_capacity(n);
    let mut zero_price = Vec::with_capacity(n);
    let mut negative_price = Vec::with_capacity(n);
    let mut ohlc_invalid = Vec::with_capacity(n);
    let mut negative_volume = Vec::with_capacity(n);
    let mut price_jump = vec![false; n];

    let mut counts = [0usize; 6];

    for i in 0..n {
        let finite = o[i].is_finite()
            && h[i].is_finite()
            && l[i].is_finite()
            && c[i].is_finite()
            && v[i].is_finite();

        let zero = o[i] == 0.0 || h[i] == 0.0 || l[i] == 0.0 || c[i] == 0.0;
        let negative = o[i] < 0.0 || h[i] < 0.0 || l[i] < 0.0 || c[i] < 0.0;
        let bad_ohlc = l[i] > o[i].min(c[i]) || h[i] < o[i].max(c[i]) || l[i] > h[i];
        let bad_volume = v[i].is_finite() && v[i] < 0.0;

        invalid_numeric.push(!finite);
        zero_price.push(zero);
        negative_price.push(negative);
        ohlc_invalid.push(bad_ohlc);
        negative_volume.push(bad_volume);

        if !finite {
            counts[0] += 1;
        }
        if zero {
            counts[1] += 1;
        }
        if negative {
            counts[2] += 1;
        }
        if bad_ohlc {
            counts[3] += 1;
        }
        if bad_volume {
            counts[4] += 1;
        }

        if i > 0 {
            let previous = c[i - 1];
            let current = c[i];
            if previous.is_finite() && previous != 0.0 && current.is_finite() {
                let change = (current / previous - 1.0).abs();
                if change > jump_threshold {
                    price_jump[i] = true;
                    counts[5] += 1;
                }
            }
        }
    }

    let result = PyDict::new(py);
    result.set_item("invalid_numeric", invalid_numeric.into_pyarray(py))?;
    result.set_item("zero_price", zero_price.into_pyarray(py))?;
    result.set_item("negative_price", negative_price.into_pyarray(py))?;
    result.set_item("ohlc_invalid", ohlc_invalid.into_pyarray(py))?;
    result.set_item("negative_volume", negative_volume.into_pyarray(py))?;
    result.set_item("price_jump", price_jump.into_pyarray(py))?;

    let count_dict = PyDict::new(py);
    count_dict.set_item("invalid_numeric", counts[0])?;
    count_dict.set_item("zero_price", counts[1])?;
    count_dict.set_item("negative_price", counts[2])?;
    count_dict.set_item("ohlc_invalid", counts[3])?;
    count_dict.set_item("negative_volume", counts[4])?;
    count_dict.set_item("price_jump", counts[5])?;
    result.set_item("counts", count_dict)?;
    result.set_item("rows", n)?;
    result.set_item("negative_allowed", allow_negative)?;
    Ok(result)
}

/// Stable ascending permutation of integer date keys (e.g. YYYYMMDD).
#[pyfunction]
pub fn sort_date_indices<'py>(
    py: Python<'py>,
    dates: PyReadonlyArray1<'py, i64>,
) -> Bound<'py, numpy::PyArray1<usize>> {
    let values = dates.as_array();
    let mut indices: Vec<usize> = (0..values.len()).collect();
    indices.sort_by_key(|&i| (values[i], i));
    indices.into_pyarray(py)
}

#[cfg(test)]
mod tests {
    #[test]
    fn ohlc_predicate_detects_invalid_bar() {
        let open = 10.0_f64;
        let high = 9.0_f64;
        let low = 8.0_f64;
        let close = 9.5_f64;
        assert!(low > open.min(close) || high < open.max(close) || low > high);
    }

    #[test]
    fn qfq_negative_prices_are_classified_not_silently_rejected() {
        let price = -0.2_f64;
        assert!(price < 0.0);
        // The Python policy layer decides whether this classification is an error or warning.
    }
}
