import numpy as np
import pandas as pd

from quant_engine_bridge import inspect_market_batch, RUST_ENGINE_AVAILABLE


def test_market_batch_matches_expected_ohlc_and_numeric_masks():
    frame = pd.DataFrame({
        "open": [10.0, 10.0, 0.0, np.nan],
        "high": [11.0, 9.0, 1.0, 12.0],
        "low": [9.0, 8.0, 0.0, 9.0],
        "close": [10.5, 9.5, 0.5, 10.0],
        "volume": [100.0, 100.0, 100.0, 100.0],
    })
    masks = inspect_market_batch(frame)
    assert masks["zero_price"].tolist() == [False, False, True, False]
    assert masks["ohlc_invalid"].tolist() == [False, True, False, False]
    assert masks["invalid_numeric"].tolist() == [False, False, False, True]


def test_qfq_negative_prices_are_classified_but_not_removed_by_policy():
    frame = pd.DataFrame({
        "open": [-0.2], "high": [-0.1], "low": [-0.3],
        "close": [-0.15], "volume": [100.0],
    })
    masks = inspect_market_batch(frame, allow_negative=True)
    assert masks["negative_price"].tolist() == [True]
    # The kernel reports facts; layer-specific policy remains in Python.
    assert len(masks["negative_price"]) == 1


def test_price_jump_mask_is_row_aligned():
    frame = pd.DataFrame({
        "open": [10.0, 10.0, 20.0],
        "high": [11.0, 11.0, 21.0],
        "low": [9.0, 9.0, 19.0],
        "close": [10.0, 10.0, 20.0],
        "volume": [1.0, 1.0, 1.0],
    })
    masks = inspect_market_batch(frame, jump_threshold=0.5)
    assert masks["price_jump"].tolist() == [False, False, True]
