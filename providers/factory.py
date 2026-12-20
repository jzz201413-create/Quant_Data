"""Create provider instances from Quant_Data AppSettings."""

from __future__ import annotations

from typing import Any

from .exceptions import ProviderNotConfiguredError
from .registry import DEFAULT_REGISTRY, ProviderRegistry

_PROVIDER_CATEGORIES = {"market", "universe", "calendar", "metadata"}


def _get_settings(settings: Any | None) -> Any:
    if settings is not None:
        return settings
    # Lazy import prevents config.py <-> providers import cycles.
    try:
        import config
    except ImportError as exc:
        raise RuntimeError(
            "Cannot load default settings. Pass an AppSettings instance "
            "or make the project config module importable."
        ) from exc
    return config.SETTINGS


def _source_settings(settings: Any, category: str) -> Any:
    if category not in _PROVIDER_CATEGORIES:
        raise ValueError(
            f"Unknown provider category {category!r}; "
            f"expected one of {sorted(_PROVIDER_CATEGORIES)}."
        )
    sources = getattr(settings, "sources", None)
    source = getattr(sources, category, None) if sources is not None else None
    if source is None:
        raise ProviderNotConfiguredError(
            f"Settings do not contain sources.{category}."
        )
    provider_name = str(getattr(source, "provider", "")).strip()
    if not provider_name:
        raise ProviderNotConfiguredError(
            f"Provider name is empty in sources.{category}."
        )
    options = getattr(source, "options", {})
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise ProviderNotConfiguredError(
            f"sources.{category}.options must be a dictionary."
        )
    return provider_name, dict(options)


def create_managed_provider(
    category: str,
    *,
    source_id: str | None = None,
    store_path: str | None = None,
    registry: ProviderRegistry = DEFAULT_REGISTRY,
):
    """Create a provider from a user-managed Data Source Management profile."""
    from source_management import DataSourceManager

    manager = DataSourceManager(store_path, registry=registry, bootstrap=False)
    if source_id is not None:
        return manager.create_provider(source_id)
    return manager.create_default_provider(category)


def create_provider(
    category: str,
    *,
    settings: Any | None = None,
    registry: ProviderRegistry = DEFAULT_REGISTRY,
):
    """Create a provider from the managed source profile when one exists.

    Explicit ``settings`` preserves the legacy deterministic configuration path
    used by tests and isolated callers. With no explicit settings, a persisted
    Config/data_sources.json store takes precedence over config.toml. If no
    managed store exists, config.toml remains the backwards-compatible source.
    """
    if settings is None and registry is DEFAULT_REGISTRY:
        try:
            import config
            managed_store = config.PROJECT_ROOT / "Config" / "data_sources.json"
            if managed_store.exists():
                return create_managed_provider(
                    category, store_path=str(managed_store), registry=registry
                )
        except ImportError:
            pass
    settings = _get_settings(settings)
    provider_name, options = _source_settings(settings, category)
    return registry.create(category, provider_name, **options)


def create_all_providers(
    *,
    settings: Any | None = None,
    registry: ProviderRegistry = DEFAULT_REGISTRY,
) -> dict[str, Any]:
    """Instantiate all four configured provider categories.

    If any category fails, the exception is raised with the category context.
    """
    settings = _get_settings(settings)
    instances: dict[str, Any] = {}
    for category in ("market", "universe", "calendar", "metadata"):
        try:
            instances[category] = create_provider(
                category, settings=settings, registry=registry
            )
        except Exception as exc:
            raise RuntimeError(
                f"Failed to initialize configured {category} provider: {exc}"
            ) from exc
    return instances
