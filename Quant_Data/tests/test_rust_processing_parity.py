"""R06: Rust/Python parity tests for market-processing kernels.

Run from the Quant_Data project root:
    python -m pytest -q tests/test_rust_processing_parity.py

These tests intentionally compare the compiled Rust implementation with the
existing NumPy fallback. They are diagnostic: failures identify contract
mismatches and should not be "fixed" by weakening assertions.
"""
import numpy as np
import pandas as pd
import pytest

import quant_engine_bridge as bridge


pytestmark = pytest.mark.skipif(
    not bridge.RUST_ENGINE_AVAILABLE,
    reason="compiled quant_engine extension is not available",
)


def _frame(open_, high, low, close, volume):
    return pd.DataFrame(
        {
            "open": np.asarray(open_, dtype=np.float64),
            "high": np.asarray(high, dtype=np.float64),
            "low": np.asarray(low, dtype=np.float64),
            "close": np.asarray(close, dtype=np.float64),
            "volume": np.asarray(volume, dtype=np.float64),
        }
    )


def _run_numpy(frame, *, allow_negative=False, jump_threshold=0.50):
    """Run the bridge's actual NumPy fallback without changing production code."""
    original = bridge.RUST_ENGINE_AVAILABLE
    try:
        bridge.RUST_ENGINE_AVAILABLE = False
        return bridge.inspect_market_batch(
            frame,
            allow_negative=allow_negative,
            jump_threshold=jump_threshold,
        )
    finally:
        bridge.RUST_ENGINE_AVAILABLE = original


def _run_rust(frame, *, allow_negative=False, jump_threshold=0.50):
    required = ("open", "high", "low", "close", "volume")
    arrays = []
    for column in required:
        if column not in frame.columns:
            values = np.full(len(frame), np.nan, dtype=np.float64)
        else:
            values = frame[column].to_numpy(dtype=np.float64, na_value=np.nan)
        arrays.append(np.ascontiguousarray(values))
    result = bridge._rust_inspect(
        *arrays, bool(allow_negative), float(jump_threshold)
    )
    return {
        key: np.asarray(result[key], dtype=bool)
        for key in (
            "invalid_numeric",
            "zero_price",
            "negative_price",
            "ohlc_invalid",
            "negative_volume",
            "price_jump",
        )
    }


def _assert_masks_equal(rust, numpy):
    assert rust.keys() == numpy.keys()
    for key in rust:
        np.testing.assert_array_equal(rust[key], numpy[key], err_msg=key)


def test_rust_matches_numpy_on_ordinary_and_boundary_market_rows():
    frame = _frame(
        [10, 10, 0, -2, 10, 10, 10, 10],
        [11, 9, 1, -1, 11, 11, 11, 11],
        [9, 8, 0, -3, 9, 9, 9, 9],
        [10.5, 9.5, 0.5, -2.5, 10, 0, 10, 10],
        [100, 100, 100, 100, 100, 100, -1, 100],
    )
    _assert_masks_equal(
        _run_rust(frame, allow_negative=True),
        _run_numpy(frame, allow_negative=True),
    )


def test_rust_matches_numpy_when_volume_contains_nan_or_infinity():
    frame = _frame(
        [10, 10, 10],
        [11, 11, 11],
        [9, 9, 9],
        [10, 10, 10],
        [100, np.nan, np.inf],
    )
    _assert_masks_equal(_run_rust(frame), _run_numpy(frame))


def test_rust_matches_numpy_for_nonfinite_ohlc_and_adjacent_jump_semantics():
    frame = _frame(
        [10, 10, 10, 10, 10, 10],
        [11, 11, 11, 11, 11, 11],
        [9, 9, 9, 9, 9, 9],
        [10, 0, 20, np.nan, 40, 10],
        [100, 100, 100, 100, 100, 100],
    )
    _assert_masks_equal(
        _run_rust(frame, jump_threshold=0.50),
        _run_numpy(frame, jump_threshold=0.50),
    )


@pytest.mark.parametrize("threshold", [-1.0, np.nan, np.inf])
def test_both_implementations_reject_invalid_jump_threshold(threshold):
    frame = _frame([10], [11], [9], [10], [100])
    with pytest.raises((ValueError, TypeError)):
        _run_rust(frame, jump_threshold=threshold)
    with pytest.raises((ValueError, TypeError)):
        _run_numpy(frame, jump_threshold=threshold)


def test_rust_date_sort_is_stable_for_duplicate_dates():
    dates = np.asarray(
        [20260103, 20260101, 20260101, 20260102, 20260103, 20260101],
        dtype=np.int64,
    )
    expected = np.lexsort((np.arange(len(dates)), dates))
    actual = np.asarray(bridge._rust_sort_indices(dates), dtype=np.int64)
    np.testing.assert_array_equal(actual, expected)


def test_rust_and_numpy_date_sort_agree_on_empty_and_singleton_inputs():
    for dates in (
        np.asarray([], dtype=np.int64),
        np.asarray([20260101], dtype=np.int64),
    ):
        expected = np.lexsort((np.arange(len(dates)), dates))
        actual = np.asarray(bridge._rust_sort_indices(dates), dtype=np.int64)
        np.testing.assert_array_equal(actual, expected)


def test_bridge_returns_row_aligned_boolean_masks_for_empty_input():
    frame = _frame([], [], [], [], [])
    masks = bridge.inspect_market_batch(frame)
    expected_keys = {
        "invalid_numeric",
        "zero_price",
        "negative_price",
        "ohlc_invalid",
        "negative_volume",
        "price_jump",
    }
    assert set(masks) == expected_keys
    for key, mask in masks.items():
        assert mask.dtype == np.bool_
        assert mask.shape == (0,)
