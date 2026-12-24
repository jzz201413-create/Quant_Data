"""Thin Python adapter for the Rust market-processing kernels.

The Python application remains responsible for file I/O, reports, metadata and
orchestration. This module passes contiguous NumPy batches to Rust and returns
row-aligned boolean masks. If the extension is unavailable, equivalent NumPy
predicates are used.
"""
from __future__ import annotations

import numpy as np

try:
    from quant_engine import inspect_market_batch as _rust_inspect
    from quant_engine import sort_date_indices as _rust_sort_indices

    RUST_ENGINE_AVAILABLE = True
except Exception:
    _rust_inspect = None
    _rust_sort_indices = None
    RUST_ENGINE_AVAILABLE = False


def _validate_jump_threshold(jump_threshold: float) -> float:
    """Enforce the same threshold contract before either backend is called."""
    try:
        threshold = float(jump_threshold)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("jump_threshold must be finite and non-negative.") from exc

    if not np.isfinite(threshold) or threshold < 0.0:
        raise ValueError("jump_threshold must be finite and non-negative.")
    return threshold


def _numpy_inspect(arrays, jump_threshold: float):
    o, h, l, c, v = (arrays[name] for name in ("open", "high", "low", "close", "volume"))

    finite = (
        np.isfinite(o)
        & np.isfinite(h)
        & np.isfinite(l)
        & np.isfinite(c)
        & np.isfinite(v)
    )

    price_jump = np.zeros(len(c), dtype=bool)
    if len(c) > 1:
        previous = c[:-1]
        current = c[1:]
        valid = np.isfinite(previous) & (previous != 0.0) & np.isfinite(current)

        changes = np.zeros(len(previous), dtype=np.float64)
        np.divide(current, previous, out=changes, where=valid)
        changes = np.abs(changes - 1.0)
        price_jump[1:] = valid & (changes > jump_threshold)

    return {
        "invalid_numeric": ~finite,
        "zero_price": (o == 0.0) | (h == 0.0) | (l == 0.0) | (c == 0.0),
        "negative_price": (o < 0.0) | (h < 0.0) | (l < 0.0) | (c < 0.0),
        "ohlc_invalid": (
            (l > np.minimum(o, c))
            | (h < np.maximum(o, c))
            | (l > h)
        ),
        "negative_volume": np.isfinite(v) & (v < 0.0),
        "price_jump": price_jump,
    }


def inspect_market_batch(frame, *, allow_negative=False, jump_threshold=0.50):
    """Inspect a DataFrame's OHLCV columns in one batch call.

    Returned masks preserve the original row order. ``allow_negative`` is
    forwarded as policy metadata; it does not alter factual classification.
    """
    threshold = _validate_jump_threshold(jump_threshold)

    required = ("open", "high", "low", "close", "volume")
    arrays = {}

    for column in required:
        if column not in frame.columns:
            arrays[column] = np.full(len(frame), np.nan, dtype=np.float64)
        else:
            arrays[column] = np.ascontiguousarray(
                frame[column].to_numpy(dtype=np.float64, na_value=np.nan)
            )

    if RUST_ENGINE_AVAILABLE:
        result = _rust_inspect(
            arrays["open"],
            arrays["high"],
            arrays["low"],
            arrays["close"],
            arrays["volume"],
            bool(allow_negative),
            threshold,
        )
        return {
            key: np.asarray(value, dtype=bool)
            for key, value in result.items()
            if key
            in {
                "invalid_numeric",
                "zero_price",
                "negative_price",
                "ohlc_invalid",
                "negative_volume",
                "price_jump",
            }
        }

    return _numpy_inspect(arrays, threshold)


def sort_date_indices(date_keys):
    """Return stable ascending indices for YYYYMMDD integer keys."""
    values = np.ascontiguousarray(np.asarray(date_keys, dtype=np.int64))
    if RUST_ENGINE_AVAILABLE:
        return np.asarray(_rust_sort_indices(values), dtype=np.int64)
    return np.lexsort((np.arange(len(values)), values))
