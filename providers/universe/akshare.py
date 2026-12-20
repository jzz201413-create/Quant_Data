"""AKShare-backed current A-share universe provider."""

from __future__ import annotations

import re
from typing import Sequence, Any

import pandas as pd

from ..base import UniverseProvider
from ..exceptions import ProviderContractError, ProviderError
from ..models import StockRecord


class AKShareUniverseProvider(UniverseProvider):
    """Fetch the current A-share universe and normalize it to StockRecord."""

    provider_name = "akshare"
    API_NAME = "stock_info_a_code_name"
    ALLOWED_PREFIXES = ("60", "68", "00", "30", "43", "83", "87", "92")

    def __init__(self, akshare_module: Any | None = None):
        # Dependency injection keeps the provider deterministic in unit tests.
        self._ak = akshare_module

    def _get_akshare(self):
        if self._ak is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise ProviderError(
                    "AKShare is required for universe provider 'akshare'."
                ) from exc
            self._ak = ak
        return self._ak

    @staticmethod
    def _normalize_symbol(value: Any) -> str | None:
        if pd.isna(value):
            return None
        symbol = str(value).strip().lower()
        symbol = re.sub(r"^(sh|sz|bj)\.", "", symbol)
        if symbol.endswith(".0"):
            symbol = symbol[:-2]
        return symbol if re.fullmatch(r"\d{6}", symbol) else None

    @staticmethod
    def _exchange(symbol: str) -> str:
        if symbol.startswith(("6",)):
            return "SSE"
        if symbol.startswith(("0", "3")):
            return "SZSE"
        if symbol.startswith(("4", "8", "92")):
            return "BSE"
        return "UNKNOWN"

    def get_universe(
        self,
        universe_name: str,
        *,
        as_of=None,
        custom_symbols: Sequence[str] | None = None,
    ) -> list[StockRecord]:
        requested = str(universe_name).strip().lower()
        if requested != "current_all":
            raise ValueError(
                f"AKShareUniverseProvider supports 'current_all', got {universe_name!r}."
            )
        if as_of is not None:
            raise ValueError(
                "AKShare current universe is a point-in-time snapshot; "
                "historical as_of queries are not supported."
            )

        api = getattr(self._get_akshare(), self.API_NAME, None)
        if not callable(api):
            raise ProviderError(f"AKShare API {self.API_NAME!r} is unavailable.")

        try:
            frame = api()
        except Exception as exc:
            raise ProviderError(f"AKShare API {self.API_NAME!r} failed: {exc}") from exc

        if not isinstance(frame, pd.DataFrame):
            raise ProviderContractError(
                f"AKShare API {self.API_NAME!r} must return a DataFrame."
            )
        if frame.empty:
            raise ProviderError("AKShare returned an empty current A-share universe.")

        column_aliases = {
            "code": "code" if "code" in frame.columns else "代码",
            "name": "name" if "name" in frame.columns else "名称",
        }
        missing = [
            standard for standard, actual in column_aliases.items()
            if actual not in frame.columns
        ]
        if missing:
            raise ProviderContractError(
                f"AKShare API {self.API_NAME!r} missing code/name columns; "
                f"available columns: {list(frame.columns)}."
            )

        allowed_custom = None
        if custom_symbols is not None:
            allowed_custom = {
                self._normalize_symbol(value) for value in custom_symbols
            }
            allowed_custom.discard(None)

        records: dict[str, StockRecord] = {}
        for _, row in frame.iterrows():
            symbol = self._normalize_symbol(row[column_aliases["code"]])
            if symbol is None or not symbol.startswith(self.ALLOWED_PREFIXES):
                continue
            if allowed_custom is not None and symbol not in allowed_custom:
                continue

            raw_name = row[column_aliases["name"]]
            name = "" if pd.isna(raw_name) else str(raw_name).strip()
            records[symbol] = StockRecord(
                symbol=symbol,
                name=name,
                exchange=self._exchange(symbol),
            )

        if not records:
            raise ProviderError("Current A-share universe resolved to zero securities.")

        return [records[key] for key in sorted(records)]
