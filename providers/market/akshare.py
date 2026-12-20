"""AKShare implementation of the canonical daily market-data contract.

The default source is Tencent (stock_zh_a_hist_tx), not Eastmoney Push2.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

import pandas as pd

from ..base import MarketDataProvider
from ..exceptions import ProviderContractError, ProviderError
from ..models import (
    MARKET_DAILY_COLUMNS,
    OPTIONAL_MARKET_DAILY_COLUMNS,
    validate_market_daily_frame,
)

# Tencent returns English field names; Eastmoney compatibility is retained for
# explicitly configured users, but is no longer the default.
_COLUMN_MAP = {
    "date": "trade_date",
    "日期": "trade_date",
    "open": "open", "开盘": "open",
    "close": "close", "收盘": "close",
    "high": "high", "最高": "high",
    "low": "low", "最低": "low",
    "volume": "volume", "成交量": "volume",
    "amount": "amount", "成交额": "amount",
    "amplitude": "amplitude", "振幅": "amplitude",
    "change_pct": "change_pct", "涨跌幅": "change_pct",
    "change_amount": "change_amount", "涨跌额": "change_amount",
    "turnover": "turnover", "换手率": "turnover",
}
_REQUIRED_SOURCE_GROUPS = {
    "trade_date": ("date", "日期"),
    "open": ("open", "开盘"),
    "close": ("close", "收盘"),
    "high": ("high", "最高"),
    "low": ("low", "最低"),
    "volume": ("volume", "成交量"),
    "amount": ("amount", "成交额"),
}
_ADJUSTMENT_MAP = {"raw": "", "qfq": "qfq", "hfq": "hfq"}


def _normalize_symbol(value: Any) -> str:
    text = str(value).strip().lower()
    text = re.sub(r"^(sh|sz|bj)[.]?", "", text)
    if text.endswith(".0"):
        text = text[:-2]
    if not re.fullmatch(r"\d{6}", text):
        raise ValueError(f"Invalid A-share symbol: {value!r}")
    return text


def _vendor_symbol(symbol: str) -> str:
    """Tencent expects sh/sz/bj prefixes rather than a bare six-digit code."""
    if symbol.startswith(("600", "601", "603", "605", "688", "689", "900")):
        return f"sh{symbol}"
    if symbol.startswith(("000", "001", "002", "003", "200", "300", "301", "302")):
        return f"sz{symbol}"
    if symbol.startswith(("4", "8", "92")):
        return f"bj{symbol}"
    raise ValueError(f"Cannot determine exchange for A-share symbol {symbol!r}.")


def _as_date(value: date | datetime | str, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"{field} must be a date, YYYYMMDD, or YYYY-MM-DD; got {value!r}")


class AKShareMarketProvider(MarketDataProvider):
    """Fetch daily A-share bars through AKShare's Tencent interface by default.

    ``raw`` maps to Tencent's empty adjustment string; ``qfq`` and ``hfq`` are
    passed through. Tencent returns volume in shares and amount in yuan after
    AKShare normalization. This provider does not retry or persist data.
    """

    provider_name = "akshare"

    def __init__(self, api: str = "stock_zh_a_hist_tx", period: str = "daily", *, akshare_module=None):
        self.api = str(api).strip()
        self.period = str(period).strip()
        if not self.api:
            raise ValueError("AKShare API name cannot be empty.")
        if self.period != "daily":
            raise ValueError("AKShareMarketProvider currently supports period='daily' only.")
        self._ak = akshare_module

    def _get_api(self):
        if self._ak is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise ProviderError(
                    "AKShare is required for provider 'akshare'. Install it in the active environment."
                ) from exc
            self._ak = ak
        function = getattr(self._ak, self.api, None)
        if not callable(function):
            raise ProviderError(f"AKShare does not expose callable API {self.api!r}.")
        return function

    def test_connection(self) -> dict[str, Any]:
        """Check local AKShare installation and configured API availability.

        This is deliberately not described as a live network test: most AKShare
        endpoints require request parameters and may be rate-limited.
        """
        self._get_api()
        return {
            "ok": True,
            "message": f"AKShare is installed and API {self.api!r} is available; remote connectivity was not tested.",
            "live_probe_performed": False,
            "probe": "local_adapter_availability",
        }

    def fetch_daily(self, symbol: str, start_date: date, end_date: date, adjustment: str = "raw") -> pd.DataFrame:
        symbol = _normalize_symbol(symbol)
        vendor_symbol = _vendor_symbol(symbol)
        start = _as_date(start_date, "start_date")
        end = _as_date(end_date, "end_date")
        if start > end:
            raise ValueError("start_date must be earlier than or equal to end_date.")
        if adjustment not in _ADJUSTMENT_MAP:
            raise ValueError(f"Unsupported adjustment {adjustment!r}; expected one of {tuple(_ADJUSTMENT_MAP)}.")

        columns = list(MARKET_DAILY_COLUMNS + OPTIONAL_MARKET_DAILY_COLUMNS)
        api = self._get_api()
        kwargs = {
            "symbol": vendor_symbol,
            "start_date": start.strftime("%Y%m%d"),
            "end_date": end.strftime("%Y%m%d"),
            "adjust": _ADJUSTMENT_MAP[adjustment],
        }
        # Tencent daily API has no period parameter; retain compatibility with
        # the prior Eastmoney API when explicitly selected in config.
        if self.api.endswith("_em"):
            kwargs["symbol"] = symbol
            kwargs["period"] = self.period
        source = api(**kwargs)
        if source is None:
            raise ProviderContractError("AKShare returned None; expected a DataFrame.")
        if not isinstance(source, pd.DataFrame):
            raise ProviderContractError(f"AKShare returned {type(source).__name__}; expected pandas.DataFrame.")
        if source.empty:
            return validate_market_daily_frame(
                pd.DataFrame(columns=columns),
                requested_symbol=symbol,
                requested_adjust=adjustment,
            ).loc[:, columns]

        missing = [canonical for canonical, candidates in _REQUIRED_SOURCE_GROUPS.items()
                   if not any(candidate in source.columns for candidate in candidates)]
        if missing:
            raise ProviderContractError(f"AKShare response is missing required market fields: {missing}")

        frame = source.rename(columns=_COLUMN_MAP).copy()
        for column in OPTIONAL_MARKET_DAILY_COLUMNS:
            if column not in frame.columns:
                frame[column] = pd.NA
        frame["symbol"] = symbol
        frame["adjust"] = adjustment
        frame = frame.loc[:, columns]
        frame["trade_date"] = pd.to_datetime(frame["trade_date"], errors="coerce")
        if frame["trade_date"].isna().any():
            raise ProviderContractError("AKShare response contains invalid trade dates.")
        for column in ("open", "high", "low", "close", "volume", "amount", *OPTIONAL_MARKET_DAILY_COLUMNS):
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frame = frame.sort_values("trade_date").reset_index(drop=True)

        # Tencent's stock_zh_a_hist_tx endpoint does not expose amplitude,
        # change_pct or change_amount. Derive missing values from the same
        # adjustment layer's previous close. The first row has no in-frame
        # previous close and therefore remains nullable; callers collecting a
        # complete history will normally have only one such row.
        previous_close = pd.to_numeric(frame["close"], errors="coerce").shift(1)
        valid_previous_close = previous_close.notna() & previous_close.ne(0)
        derived_metrics = {
            "amplitude": (frame["high"] - frame["low"]) / previous_close * 100.0,
            "change_pct": (frame["close"] - previous_close) / previous_close * 100.0,
            "change_amount": frame["close"] - previous_close,
        }
        for column, derived_values in derived_metrics.items():
            existing_values = pd.to_numeric(frame[column], errors="coerce")
            frame[column] = existing_values.where(
                existing_values.notna(), derived_values.where(valid_previous_close)
            )

        frame = frame[frame["trade_date"].dt.date.between(start, end)].copy()
        try:
            return validate_market_daily_frame(
                frame, requested_symbol=symbol, requested_adjust=adjustment
            ).loc[:, columns]
        except (TypeError, ValueError) as exc:
            raise ProviderContractError(f"AKShare data violates the market-data contract: {exc}") from exc
