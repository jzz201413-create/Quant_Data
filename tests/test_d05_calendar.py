from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from providers import (
    AKShareCalendarProvider,
    CalendarProvider,
    DEFAULT_REGISTRY,
    create_provider,
)
from providers.exceptions import ProviderContractError


class FakeAKShare:
    def __init__(self, frame):
        self.frame = frame
        self.calls = 0

    def calendar_trade_date_hist_sina(self):
        self.calls += 1
        return self.frame.copy()


def test_calendar_returns_sorted_unique_dates_inclusive_range():
    fake = FakeAKShare(
        pd.DataFrame(
            {
                "trade_date": [
                    "2024-01-03",
                    "2024-01-02",
                    "2024-01-03",
                    "2024-01-08",
                ]
            }
        )
    )
    provider = AKShareCalendarProvider(akshare_module=fake)

    result = provider.get_trade_dates(
        date(2024, 1, 2), date(2024, 1, 3), "SSE"
    )

    assert result == [date(2024, 1, 2), date(2024, 1, 3)]
    assert all(type(value) is date for value in result)
    assert fake.calls == 1


def test_calendar_accepts_mainland_exchange_labels():
    frame = pd.DataFrame({"trade_date": ["2024-01-02"]})
    for exchange in ("SSE", "SZSE", "BSE", "ALL"):
        provider = AKShareCalendarProvider(
            akshare_module=FakeAKShare(frame)
        )
        assert provider.get_trade_dates(
            date(2024, 1, 2), date(2024, 1, 2), exchange
        ) == [date(2024, 1, 2)]


def test_is_trade_day_uses_calendar_contract():
    provider = AKShareCalendarProvider(
        akshare_module=FakeAKShare(
            pd.DataFrame({"trade_date": ["2024-01-02"]})
        )
    )
    assert provider.is_trade_day(date(2024, 1, 2)) is True
    assert provider.is_trade_day(date(2024, 1, 3)) is False


def test_empty_calendar_returns_empty_list():
    provider = AKShareCalendarProvider(
        akshare_module=FakeAKShare(pd.DataFrame({"trade_date": []}))
    )
    assert provider.get_trade_dates(
        date(2024, 1, 1), date(2024, 1, 31)
    ) == []


def test_invalid_source_schema_raises_contract_error():
    provider = AKShareCalendarProvider(
        akshare_module=FakeAKShare(pd.DataFrame({"date": ["2024-01-02"]}))
    )
    with pytest.raises(ProviderContractError, match="trade_date"):
        provider.get_trade_dates(date(2024, 1, 1), date(2024, 1, 31))


def test_invalid_source_date_raises_contract_error():
    provider = AKShareCalendarProvider(
        akshare_module=FakeAKShare(
            pd.DataFrame({"trade_date": ["not-a-date"]})
        )
    )
    with pytest.raises(ProviderContractError, match="invalid"):
        provider.get_trade_dates(date(2024, 1, 1), date(2024, 1, 31))


def test_invalid_range_and_exchange_are_rejected():
    provider = AKShareCalendarProvider(
        akshare_module=FakeAKShare(pd.DataFrame({"trade_date": []}))
    )
    with pytest.raises(ValueError, match="start_date"):
        provider.get_trade_dates(date(2024, 2, 1), date(2024, 1, 1))
    with pytest.raises(ValueError, match="Unsupported exchange"):
        provider.get_trade_dates(
            date(2024, 1, 1), date(2024, 1, 31), "NYSE"
        )


def test_builtin_registry_registration():
    assert issubclass(AKShareCalendarProvider, CalendarProvider)
    assert DEFAULT_REGISTRY.get(
        "calendar", "akshare"
    ) is AKShareCalendarProvider


def test_factory_creates_calendar_provider_from_settings():
    settings = SimpleNamespace(
        sources=SimpleNamespace(
            calendar=SimpleNamespace(
                provider="akshare",
                options={"api": "calendar_trade_date_hist_sina"},
            )
        )
    )
    provider = create_provider("calendar", settings=settings)
    assert isinstance(provider, AKShareCalendarProvider)


def test_calendar_api_failure_raises_provider_error():
    import pytest

    from providers.calendar.akshare import AKShareCalendarProvider
    from providers.exceptions import ProviderError

    class MockAKShare:
        @staticmethod
        def calendar_trade_date_hist_sina():
            raise RuntimeError("network timeout")

    provider = AKShareCalendarProvider(
        akshare_module=MockAKShare()
    )

    with pytest.raises(ProviderError, match="network timeout"):
        provider.get_trade_dates(
            date(2026, 1, 1),
            date(2026, 1, 31),
        )
