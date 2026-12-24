"""Cross-language API-boundary and behavior parity tests.

Set QUANT_DATA_ROOT to the Quant_Data repository root, then run:
    python -m pytest tests/test_contract_parity.py -v
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

QUANT_DATA_ROOT = Path(
    os.environ.get(
        "QUANT_DATA_ROOT",
        str(Path.home() / "Desktop" / "Quant_Data"),
    )
).resolve()

if not (QUANT_DATA_ROOT / "providers" / "models.py").is_file():
    raise RuntimeError(
        "Cannot locate Quant_Data/providers/models.py. Set QUANT_DATA_ROOT "
        "to the Quant_Data repository root."
    )

sys.path.insert(0, str(QUANT_DATA_ROOT))

import quant_engine  # noqa: E402
from providers.models import normalize_adjustment as py_normalize_adjustment  # noqa: E402
from providers.models import normalize_symbol as py_normalize_symbol  # noqa: E402
from qlib_converter import (  # noqa: E402
    ConversionError,
    to_qlib_instrument as py_to_qlib_instrument,
)


# ---------------------------------------------------------------------------
# normalize_symbol: Python accepts Any and first applies str(value).
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "value",
    [
        "1",
        " 1 ",
        "000001",
        "600000.0",
        " 600000.0 ",
        "830001",
        1,
        1.0,
        "1.0",
    ],
)
def test_symbol_normalization_matches_python_for_dynamic_types(value: object) -> None:
    expected = py_normalize_symbol(value)
    actual = quant_engine.normalize_symbol(value)
    assert actual == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "SH600000",
        "1000000",
        "nan",
        "none",
        "null",
        "000001.00",
        None,
        float("nan"),
    ],
)
def test_invalid_symbols_are_rejected_by_both(value: object) -> None:
    with pytest.raises(ValueError):
        py_normalize_symbol(value)
    with pytest.raises(ValueError):
        quant_engine.normalize_symbol(value)


# ---------------------------------------------------------------------------
# normalize_adjustment: None and non-string NaN are null errors; other
# non-string scalar values are stringified and then rejected as unsupported.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "value",
    [
        "",
        "raw",
        "RAW",
        "bfq",
        "BFQ",
        "none",
        "unadjusted",
        "qfq",
        "QFQ",
        "hfq",
        " HFQ ",
    ],
)
def test_adjustment_normalization_matches_python(value: object) -> None:
    expected = py_normalize_adjustment(value)
    actual = quant_engine.normalize_adjustment(value)
    assert actual == expected


@pytest.mark.parametrize("value", [None, float("nan")])
def test_null_adjustments_raise_value_error(value: object) -> None:
    with pytest.raises(ValueError):
        py_normalize_adjustment(value)
    with pytest.raises(ValueError):
        quant_engine.normalize_adjustment(value)


@pytest.mark.parametrize("value", [1, 1.0, "split-adjusted", "forward-adjusted", "unknown"])
def test_unsupported_adjustments_raise_value_error(value: object) -> None:
    with pytest.raises(ValueError):
        py_normalize_adjustment(value)
    with pytest.raises(ValueError):
        quant_engine.normalize_adjustment(value)


# ---------------------------------------------------------------------------
# to_qlib_instrument follows qlib_converter's own conversion rules, not
# normalize_symbol's rules. In particular, it does not strip a trailing .0.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("600000", "sh600000"),
        ("900001", "sh900001"),
        ("000001", "sz000001"),
        ("200001", "sz200001"),
        ("300001", "sz300001"),
        ("430001", "bj430001"),
        ("830001", "bj830001"),
        ("1", "sz000001"),
        (1, "sz000001"),
        ("", "sz000000"),
        (" 1 ", "sz000001"),
    ],
)
def test_qlib_instrument_mapping_matches_python(value: object, expected: str) -> None:
    assert py_to_qlib_instrument(value) == expected
    assert quant_engine.to_qlib_instrument(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "100001",
        "SH600000",
        "1000000",
        "1.0",
        1.0,
        None,
        float("nan"),
    ],
)
def test_invalid_qlib_instruments_raise_runtime_error(value: object) -> None:
    # qlib_converter.ConversionError subclasses RuntimeError.
    with pytest.raises(ConversionError):
        py_to_qlib_instrument(value)
    with pytest.raises(RuntimeError):
        quant_engine.to_qlib_instrument(value)


# ---------------------------------------------------------------------------
# calculate_returns has no matching Python API in the supplied Quant_Data
# sources. Validate its mathematical output and Python binding type behavior.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "prices",
    [
        [100, 105],
        [100.0, 105.0, 103.0, 110.0],
        [1.0, 1.0, 1.0],
        [0.5, 0.75, 0.6],
        (100, 110, 121),
    ],
)
def test_return_calculation_matches_reference_formula(prices: object) -> None:
    numeric_prices = list(prices)  # type: ignore[arg-type]
    expected = [
        float(numeric_prices[index]) / float(numeric_prices[index - 1]) - 1.0
        for index in range(1, len(numeric_prices))
    ]
    actual = quant_engine.calculate_returns(prices)
    assert len(actual) == len(expected)
    for observed, reference in zip(actual, expected):
        assert observed == pytest.approx(reference, rel=1e-12, abs=1e-12)


@pytest.mark.parametrize(
    "prices",
    [
        [],
        [100.0],
        [100.0, 0.0],
        [100.0, -1.0],
        [100.0, float("nan")],
        [100.0, float("inf")],
    ],
)
def test_invalid_return_values_raise_value_error(prices: list[float]) -> None:
    with pytest.raises(ValueError):
        quant_engine.calculate_returns(prices)


@pytest.mark.parametrize(
    "prices",
    [
        [100.0, "105.0"],
        [100.0, None],
        [100.0, object()],
    ],
)
def test_non_numeric_return_elements_raise_type_error(prices: list[object]) -> None:
    with pytest.raises(TypeError):
        quant_engine.calculate_returns(prices)
