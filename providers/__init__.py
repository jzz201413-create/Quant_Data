"""Quant_Data provider interfaces, registry, and factory helpers."""

from .base import (
    CalendarProvider,
    MarketDataProvider,
    MetadataProvider,
    UniverseProvider,
)
from .models import (
    MARKET_DAILY_COLUMNS,
    OPTIONAL_MARKET_DAILY_COLUMNS,
    CANONICAL_MARKET_DAILY_COLUMNS,
    MARKET_DAILY_SCHEMA_VERSION,
    MARKET_DAILY_PRIMARY_KEY,
    MARKET_DAILY_FIELD_SPECS,
    SUPPORTED_ADJUSTMENTS,
    normalize_adjustment,
    normalize_symbol,
    StockMetadata,
    StockRecord,
    validate_market_daily_frame,
)
from .factory import create_all_providers, create_provider, create_managed_provider
from .registry import DEFAULT_REGISTRY, ProviderRegistry, register_provider

__all__ = [
    "CalendarProvider",
    "MarketDataProvider",
    "MetadataProvider",
    "UniverseProvider",
    "MARKET_DAILY_COLUMNS",
    "OPTIONAL_MARKET_DAILY_COLUMNS",
    "CANONICAL_MARKET_DAILY_COLUMNS",
    "MARKET_DAILY_SCHEMA_VERSION",
    "MARKET_DAILY_PRIMARY_KEY",
    "MARKET_DAILY_FIELD_SPECS",
    "SUPPORTED_ADJUSTMENTS",
    "normalize_adjustment",
    "normalize_symbol",
    "StockMetadata",
    "StockRecord",
    "validate_market_daily_frame",
    "ProviderRegistry",
    "DEFAULT_REGISTRY",
    "register_provider",
    "create_provider",
    "create_managed_provider",
    "create_all_providers",
]

# Import built-in implementations so they are registered before create_provider().
from .market import AKShareMarketProvider
from .universe import CSVUniverseProvider
from .metadata import AKShareMetadataProvider
from .calendar import AKShareCalendarProvider
from .universe.akshare import AKShareUniverseProvider
DEFAULT_REGISTRY.register(
    "universe",
    "akshare",
    AKShareUniverseProvider,
)
DEFAULT_REGISTRY.register("market", "akshare", AKShareMarketProvider)
DEFAULT_REGISTRY.register("universe", "csv", CSVUniverseProvider)
DEFAULT_REGISTRY.register("metadata", "akshare", AKShareMetadataProvider)
DEFAULT_REGISTRY.register("calendar", "akshare", AKShareCalendarProvider)

__all__ += [
    "AKShareMarketProvider",
    "CSVUniverseProvider",
    "AKShareMetadataProvider",
    "AKShareCalendarProvider",
]
