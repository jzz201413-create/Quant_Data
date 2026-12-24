"""AKShare-backed A-share trading calendar provider."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from ..base import CalendarProvider
from ..exceptions import ProviderContractError, ProviderError


class AKShareCalendarProvider(CalendarProvider):
    """Trading calendar backed by AKShare's Sina calendar interface.

    AKShare's tool_trade_date_hist_sina() returns one unified mainland
    A-share trading calendar. SSE, SZSE and BSE are accepted as interface
    exchange labels, but the upstream source does not provide exchange-
    specific calendars; all three therefore use the same returned dates.
    """

    provider_name = "akshare"
    SUPPORTED_EXCHANGES = {"SSE", "SZSE", "BSE", "ALL"}

    def __init__(
        self,
        api: str = "calendar_trade_date_hist_sina",
        *,
        akshare_module: Any | None = None,
    ) -> None:
        self.api = str(api).strip()
        if not self.api:
            raise ValueError("AKShare calendar API name cannot be empty.")
        self._ak = akshare_module

    def _get_api(self):
        if self._ak is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise ProviderError(
                    "AKShare is required for provider 'akshare'. "
                    "Install it in the active environment."
                ) from exc
            self._ak = ak

        function = getattr(self._ak, self.api, None)
        if not callable(function):
            raise ProviderError(
                f"AKShare does not expose callable calendar API {self.api!r}."
            )
        return function

    @staticmethod
    def _validate_date(value: date, name: str) -> None:
        # datetime is a subclass of date, but the contract asks for date.
        from datetime import datetime

        if not isinstance(value, date) or isinstance(value, datetime):
            raise TypeError(
                f"{name} must be datetime.date, got {type(value).__name__}.")

    def get_trade_dates(
        self,
        start_date: date,
        end_date: date,
        exchange: str = "SSE",
    ) -> list[date]:
        self._validate_date(start_date, "start_date")
        self._validate_date(end_date, "end_date")

        if start_date > end_date:
            raise ValueError(
                "start_date must be less than or equal to end_date.")

        normalized_exchange = str(exchange).strip().upper()
        if normalized_exchange not in self.SUPPORTED_EXCHANGES:
            raise ValueError(
                f"Unsupported exchange {exchange!r}; expected one of "
                f"{sorted(self.SUPPORTED_EXCHANGES)}."
            )

        try:
            source = self._get_api()()
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"AKShare calendar API {self.api!r} failed: {exc}"
            ) from exc
        if not isinstance(source, pd.DataFrame):
            raise ProviderContractError(
                f"AKShare calendar API {self.api!r} must return a pandas DataFrame."
            )
        if "trade_date" not in source.columns:
            raise ProviderContractError(
                "AKShare calendar response is missing required column 'trade_date'."
            )
        if source.empty:
            return []

        parsed = pd.to_datetime(source["trade_date"], errors="coerce")
        if parsed.isna().any():
            bad_count = int(parsed.isna().sum())
            raise ProviderContractError(
                f"AKShare calendar contains {bad_count} invalid trade_date value(s)."
            )

        dates = sorted(set(parsed.dt.date.tolist()))
        return [
            value for value in dates
            if start_date <= value <= end_date
        ]
