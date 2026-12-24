"""Abstract interfaces for pluggable data sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import Sequence

import pandas as pd

from .models import StockMetadata, StockRecord


class MarketDataProvider(ABC):
    """Historical market data source.

    Implementations must return the canonical schema defined in models.py.
    `adjustment` uses Quant_Data values: raw, qfq, hfq.
    """

    provider_name: str

    @abstractmethod
    def fetch_daily(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        adjustment: str = "raw",
    ) -> pd.DataFrame:
        """Fetch one security's daily bars in canonical format."""
        raise NotImplementedError


class UniverseProvider(ABC):
    """Security-universe source."""

    provider_name: str

    @abstractmethod
    def get_universe(
        self,
        universe_name: str,
        *,
        as_of: date | None = None,
        custom_symbols: Sequence[str] | None = None,
    ) -> list[StockRecord]:
        """Return a normalized security universe."""
        raise NotImplementedError


class CalendarProvider(ABC):
    """Trading-calendar source."""

    provider_name: str

    @abstractmethod
    def get_trade_dates(
        self,
        start_date: date,
        end_date: date,
        exchange: str = "SSE",
    ) -> list[date]:
        """Return sorted, unique trading dates within the inclusive range."""
        raise NotImplementedError

    def is_trade_day(self, value: date, exchange: str = "SSE") -> bool:
        """Default implementation based on get_trade_dates."""
        return value in self.get_trade_dates(value, value, exchange)


class MetadataProvider(ABC):
    """Security reference-data source."""

    provider_name: str

    @abstractmethod
    def get_stock_metadata(
        self,
        symbols: Sequence[str] | None = None,
    ) -> list[StockMetadata]:
        """Return listing/delisting and descriptive metadata."""
        raise NotImplementedError
