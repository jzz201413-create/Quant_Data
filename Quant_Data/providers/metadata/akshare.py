"""AKShare security metadata provider.

Supported exchanges:
- Shanghai Stock Exchange (SH)
- Shenzhen Stock Exchange (SZ)

Not currently supported:
- Beijing Stock Exchange (BJ)
"""

from __future__ import annotations

import re
from datetime import date
from typing import Sequence

import pandas as pd

from providers.base import MetadataProvider
from providers.exceptions import ProviderContractError, ProviderError
from providers.models import StockMetadata


class AKShareMetadataProvider(MetadataProvider):
    """Retrieve and normalize A-share security metadata."""

    provider_name = "akshare"

    API_NAMES = {
        "sh_current": "stock_info_sh_name_code",
        "sz_current": "stock_info_sz_name_code",
        "sh_delist": "stock_info_sh_delist",
        "sz_delist": "stock_info_sz_delist",
    }

    def __init__(self, akshare_module=None):
        self._ak = akshare_module

    # ---------------------------------------------------------
    # AKShare loading
    # ---------------------------------------------------------

    def _get_akshare(self):
        if self._ak is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise ProviderError(
                    "AKShare is required for provider 'akshare'."
                ) from exc

            self._ak = ak

        return self._ak

    def _fetch(self, api_name: str) -> pd.DataFrame:
        ak = self._get_akshare()

        function = getattr(ak, api_name, None)

        if not callable(function):
            raise ProviderError(
                f"AKShare API {api_name!r} is unavailable."
            )

        try:
            frame = function()
        except Exception as exc:
            raise ProviderError(
                f"AKShare API {api_name!r} failed: {exc}"
            ) from exc

        if not isinstance(frame, pd.DataFrame):
            raise ProviderContractError(
                f"AKShare API {api_name!r} must return DataFrame."
            )

        return frame.copy()

    # ---------------------------------------------------------
    # Normalization helpers
    # ---------------------------------------------------------

    @staticmethod
    def _normalize_symbol(value) -> str | None:
        if pd.isna(value):
            return None

        symbol = str(value).strip()

        if not symbol:
            return None

        # Handle accidental float-like codes.
        if re.fullmatch(r"\d+\.0", symbol):
            symbol = symbol[:-2]

        if not symbol.isdigit():
            return None

        symbol = symbol.zfill(6)

        if len(symbol) != 6:
            return None

        return symbol

    @staticmethod
    def _normalize_name(value) -> str:
        if pd.isna(value):
            return ""

        return re.sub(r"\s+", "", str(value)).strip()

    @staticmethod
    def _parse_date(value) -> date | None:
        if pd.isna(value):
            return None

        value = str(value).strip()

        if not value:
            return None

        parsed = pd.to_datetime(value, errors="coerce")

        if pd.isna(parsed):
            raise ProviderContractError(
                f"Invalid metadata date: {value!r}"
            )

        return parsed.date()

    @staticmethod
    def _validate_columns(
        frame: pd.DataFrame,
        required: Sequence[str],
        source: str,
    ) -> None:
        missing = [
            column
            for column in required
            if column not in frame.columns
        ]

        if missing:
            raise ProviderContractError(
                f"{source} missing columns: {missing}"
            )

    # ---------------------------------------------------------
    # Source adapters
    # ---------------------------------------------------------

    def _parse_current(
        self,
        frame: pd.DataFrame,
        exchange: str,
    ) -> list[StockMetadata]:

        if exchange == "SH":
            code_col = "证券代码"
            name_col = "证券简称"
            date_col = "上市日期"

        elif exchange == "SZ":
            code_col = "A股代码"
            name_col = "A股简称"
            date_col = "A股上市日期"

        else:
            raise ValueError(f"Unsupported exchange: {exchange}")

        self._validate_columns(
            frame,
            [code_col, name_col, date_col],
            f"{exchange}_CURRENT",
        )

        records = []

        for _, row in frame.iterrows():

            symbol = self._normalize_symbol(row[code_col])

            if symbol is None:
                continue

            # Exclude non-A-share Shanghai securities.
            if exchange == "SH" and not symbol.startswith("6"):
                continue

            name = self._normalize_name(row[name_col])

            if not name:
                continue

            list_date = self._parse_date(row[date_col])

            records.append(
                StockMetadata(
                    symbol=symbol,
                    name=name,
                    list_date=list_date,
                    delist_date=None,
                    exchange=exchange,
                )
            )

        return records

    def _parse_delisted(
        self,
        frame: pd.DataFrame,
        exchange: str,
    ) -> list[StockMetadata]:

        if exchange == "SH":
            code_col = "公司代码"
            name_col = "公司简称"
            date_col = "上市日期"

            # IMPORTANT:
            # 暂停上市日期 != 终止上市日期
            delist_date_col = None

        elif exchange == "SZ":
            code_col = "证券代码"
            name_col = "证券简称"
            date_col = "上市日期"
            delist_date_col = "终止上市日期"

        else:
            raise ValueError(f"Unsupported exchange: {exchange}")

        required = [code_col, name_col, date_col]

        if delist_date_col:
            required.append(delist_date_col)

        self._validate_columns(
            frame,
            required,
            f"{exchange}_DELIST",
        )

        records = []

        for _, row in frame.iterrows():

            symbol = self._normalize_symbol(row[code_col])

            if symbol is None:
                continue

            if exchange == "SH" and not symbol.startswith("6"):
                continue

            name = self._normalize_name(row[name_col])

            if not name:
                continue

            list_date = self._parse_date(row[date_col])

            delist_date = None

            if delist_date_col:
                delist_date = self._parse_date(
                    row[delist_date_col]
                )

            records.append(
                StockMetadata(
                    symbol=symbol,
                    name=name,
                    list_date=list_date,
                    delist_date=delist_date,
                    exchange=exchange,
                )
            )

        return records

    # ---------------------------------------------------------
    # Merge
    # ---------------------------------------------------------

    @staticmethod
    def _merge_records(
        records: list[StockMetadata],
    ) -> list[StockMetadata]:

        merged: dict[str, StockMetadata] = {}

        for record in records:

            existing = merged.get(record.symbol)

            if existing is None:
                merged[record.symbol] = record
                continue

            if existing.exchange != record.exchange:
                raise ProviderContractError(
                    f"Conflicting exchanges for "
                    f"{record.symbol}: "
                    f"{existing.exchange} vs {record.exchange}"
                )

            # Prefer current-security descriptive metadata.
            name = existing.name or record.name

            list_date = (
                existing.list_date
                or record.list_date
            )

            # Only confirmed termination dates are retained.
            delist_date = (
                existing.delist_date
                or record.delist_date
            )

            merged[record.symbol] = StockMetadata(
                symbol=record.symbol,
                name=name,
                list_date=list_date,
                delist_date=delist_date,
                exchange=existing.exchange,
            )

        return sorted(
            merged.values(),
            key=lambda item: item.symbol,
        )

    # ---------------------------------------------------------
    # Public interface
    # ---------------------------------------------------------

    def get_stock_metadata(
        self,
        symbols: Sequence[str] | None = None,
    ) -> list[StockMetadata]:

        # Fetch all four sources.
        sh_current = self._fetch(
            self.API_NAMES["sh_current"]
        )

        sz_current = self._fetch(
            self.API_NAMES["sz_current"]
        )

        sh_delist = self._fetch(
            self.API_NAMES["sh_delist"]
        )

        sz_delist = self._fetch(
            self.API_NAMES["sz_delist"]
        )

        records = []

        records.extend(
            self._parse_current(sh_current, "SH")
        )

        records.extend(
            self._parse_current(sz_current, "SZ")
        )

        records.extend(
            self._parse_delisted(sh_delist, "SH")
        )

        records.extend(
            self._parse_delisted(sz_delist, "SZ")
        )

        result = self._merge_records(records)

        # Optional symbol filtering.
        if symbols is not None:

            requested = {
                self._normalize_symbol(symbol)
                for symbol in symbols
            }

            requested.discard(None)

            result = [
                record
                for record in result
                if record.symbol in requested
            ]

        return result
