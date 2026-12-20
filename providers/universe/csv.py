"""CSV-backed security-universe provider."""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Sequence, Any

import pandas as pd

from ..base import UniverseProvider
from ..exceptions import ProviderError, ProviderContractError
from ..models import StockRecord

_CODE_ALIASES = ("symbol", "code", "stock_code", "stockcode",
                 "ts_code", "证券代码", "股票代码", "代码")
_NAME_ALIASES = ("name", "stock_name", "stockname",
                 "证券简称", "股票名称", "名称", "code_name")
_DATE_ALIASES = ("queryDate", "query_date",
                 "snapshot_date", "date", "trade_date")


def _normalize_symbol(value: Any) -> str | None:
    if pd.isna(value):
        return None
    text = str(value).strip().lower()
    text = re.sub(r"^(sh|sz|bj)\.", "", text)
    if text.endswith(".0"):
        text = text[:-2]
    return text if re.fullmatch(r"\d{6}", text) else None


def _exchange(symbol: str) -> str:
    if symbol.startswith("6"):
        return "SSE"
    if symbol.startswith(("0", "3")):
        return "SZSE"
    if symbol.startswith(("4", "8", "92")):
        return "BSE"
    return "UNKNOWN"


def _parse_date(value: date | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value), "%Y-%m-%d").date()


class CSVUniverseProvider(UniverseProvider):
    """Load a configured CSV file and return normalized, deduplicated records.

    For historical snapshot files, the latest observed name is retained and
    contiguous observations (gaps <=14 days) are preserved as metadata. ``as_of``
    filters against these observed intervals; it does not claim official index
    effective dates.
    """

    provider_name = "csv"

    def __init__(self, path: str | Path, dataset: str | None = None, *, code_column: str | None = None, name_column: str | None = None, encoding: str = "utf-8-sig"):
        raw_path = Path(path).expanduser()
        if not raw_path.is_absolute():
            try:
                import config
                raw_path = config.PROJECT_ROOT / raw_path
            except (ImportError, AttributeError):
                raw_path = Path.cwd() / raw_path
        self.path = raw_path.resolve()
        self.dataset = str(dataset).strip() if dataset else None
        self.code_column = code_column
        self.name_column = name_column
        self.encoding = encoding

    def _read(self) -> pd.DataFrame:
        if not self.path.is_file():
            raise ProviderError(
                f"Universe CSV file does not exist: {self.path}")
        errors = []
        encodings = list(dict.fromkeys(
            [self.encoding, "utf-8-sig", "utf-8", "gbk"]))
        for encoding in encodings:
            try:
                return pd.read_csv(self.path, dtype=str, encoding=encoding)
            except UnicodeDecodeError as exc:
                errors.append(f"{encoding}: {exc}")
        raise ProviderError(
            "Could not decode universe CSV. Tried: " + "; ".join(errors))

    @staticmethod
    def _find_column(columns, explicit, aliases, label):
        if explicit:
            if explicit not in columns:
                raise ProviderContractError(
                    f"Configured {label} column {explicit!r} not found. Available: {list(columns)}")
            return explicit
        lowered = {str(column).strip().lower(): column for column in columns}
        for alias in aliases:
            if alias.lower() in lowered:
                return lowered[alias.lower()]
        raise ProviderContractError(
            f"Cannot identify {label} column. Tried aliases: {aliases}.")

    def get_universe(self, universe_name: str, *, as_of: date | None = None, custom_symbols: Sequence[str] | None = None) -> list[StockRecord]:
        requested_name = str(universe_name).strip()
        if self.dataset and requested_name != self.dataset:
            raise ValueError(
                f"Requested universe {requested_name!r} does not match configured dataset {self.dataset!r}.")
        frame = self._read()
        code_col = self._find_column(
            frame.columns, self.code_column, _CODE_ALIASES, "code")
        name_col = self._find_column(frame.columns, self.name_column, _NAME_ALIASES, "name") if (self.name_column or any(
            str(c).strip().lower() in {a.lower() for a in _NAME_ALIASES} for c in frame.columns)) else None
        date_col = next((c for c in frame.columns if str(c).strip().lower() in {
                        a.lower() for a in _DATE_ALIASES}), None)

        frame = frame.copy()
        frame["_symbol"] = frame[code_col].map(_normalize_symbol)
        frame = frame.dropna(subset=["_symbol"])
        if frame.empty:
            raise ProviderError(
                f"Universe CSV contains no valid six-digit security codes: {self.path}")
        frame["_name"] = frame[name_col].fillna(
            "").astype(str).str.strip() if name_col else ""

        intervals: dict[str, list[dict[str, str]]] = {}
        if date_col:
            frame["_date"] = pd.to_datetime(
                frame[date_col], errors="coerce").dt.normalize()
            for symbol, values in frame.dropna(subset=["_date"]).groupby("_symbol")["_date"]:
                dates = sorted(pd.Timestamp(v) for v in values.unique())
                groups: list[list[pd.Timestamp]] = []
                current: list[pd.Timestamp] = []
                for value in dates:
                    if current and (value - current[-1]).days > 14:
                        groups.append(current)
                        current = []
                    current.append(value)
                if current:
                    groups.append(current)
                intervals[symbol] = [
                    {"start_date": group[0].date().isoformat(
                    ), "end_date": group[-1].date().isoformat(), "source": "csv_observations"}
                    for group in groups
                ]
            frame = frame.sort_values("_date", na_position="first")
        latest = frame.drop_duplicates("_symbol", keep="last")

        target_date = _parse_date(as_of)
        if target_date is not None and date_col is None:
            raise ProviderContractError(
                "CSV universe does not contain a date column; "
                "historical as_of queries are unavailable."
            )
        allowed = None
        if target_date is not None and date_col:
            allowed = {
                symbol for symbol, groups in intervals.items()
                if any(date.fromisoformat(g["start_date"]) <= target_date <= date.fromisoformat(g["end_date"]) for g in groups)
            }
        records = []
        for _, row in latest.iterrows():
            symbol = row["_symbol"]
            if allowed is not None and symbol not in allowed:
                continue
            if custom_symbols is not None:
                custom = {_normalize_symbol(v) for v in custom_symbols}
                custom.discard(None)
                if symbol not in custom:
                    continue
            extra = {}
            if symbol in intervals:
                extra["membership_intervals"] = intervals[symbol]
                extra["universe_mode"] = requested_name
            records.append(StockRecord(
                symbol=symbol, name=row["_name"], exchange=_exchange(symbol), extra=extra))
        if not records:
            raise ProviderError(
                f"Universe {requested_name!r} resolved to zero securities.")
        return sorted(records, key=lambda item: item.symbol)


def test_csv_universe_as_of_requires_date_column(tmp_path):
    import pytest
    from datetime import date

    from providers.universe.csv import CSVUniverseProvider
    from providers.exceptions import ProviderContractError

    csv_path = tmp_path / "universe.csv"

    csv_path.write_text(
        "symbol,name\n"
        "000001,平安银行\n"
        "600000,浦发银行\n",
        encoding="utf-8-sig",
    )

    provider = CSVUniverseProvider(csv_path)

    with pytest.raises(ProviderContractError):
        provider.get_universe(
            "test",
            as_of=date(2020, 1, 1),
        )
