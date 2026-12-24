"""Registry for Quant_Data provider implementations."""

from __future__ import annotations

from typing import Any, TypeVar

from .base import (
    CalendarProvider,
    MarketDataProvider,
    MetadataProvider,
    UniverseProvider,
)
from .exceptions import ProviderContractError, ProviderNotFoundError

ProviderT = TypeVar("ProviderT")
_PROVIDER_BASES = {
    "market": MarketDataProvider,
    "universe": UniverseProvider,
    "calendar": CalendarProvider,
    "metadata": MetadataProvider,
}


class ProviderRegistry:
    """A typed registry mapping (provider category, provider name) to classes."""

    def __init__(self) -> None:
        self._providers: dict[str, dict[str, type]] = {
            category: {} for category in _PROVIDER_BASES
        }

    @staticmethod
    def _normalize(value: str) -> str:
        normalized = str(value).strip().lower()
        if not normalized:
            raise ValueError("Provider category/name cannot be empty.")
        return normalized

    def register(
        self,
        category: str,
        name: str,
        implementation: type,
        *,
        replace: bool = False,
    ) -> type:
        category = self._normalize(category)
        name = self._normalize(name)

        if category not in _PROVIDER_BASES:
            raise ProviderContractError(
                f"Unknown provider category {category!r}; "
                f"expected one of {sorted(_PROVIDER_BASES)}."
            )

        expected_base = _PROVIDER_BASES[category]
        if not isinstance(implementation, type) or not issubclass(
            implementation, expected_base
        ):
            raise ProviderContractError(
                f"{implementation!r} is not an implementation of "
                f"{expected_base.__name__}."
            )

        declared_name = getattr(implementation, "provider_name", None)
        if not isinstance(declared_name, str) or declared_name.strip().lower() != name:
            raise ProviderContractError(
                f"{implementation.__name__}.provider_name must equal {name!r}; "
                f"got {declared_name!r}."
            )

        if getattr(implementation, "__abstractmethods__", None):
            raise ProviderContractError(
                f"{implementation.__name__} is abstract and cannot be registered."
            )

        existing = self._providers[category].get(name)
        if existing is not None and existing is not implementation and not replace:
            raise ProviderContractError(
                f"Provider {category}:{name} is already registered. "
                "Pass replace=True to replace it explicitly."
            )

        self._providers[category][name] = implementation
        return implementation

    def get(self, category: str, name: str) -> type:
        category = self._normalize(category)
        name = self._normalize(name)

        if category not in _PROVIDER_BASES:
            raise ProviderContractError(f"Unknown provider category: {category!r}.")

        try:
            return self._providers[category][name]
        except KeyError as exc:
            available = sorted(self._providers[category])
            raise ProviderNotFoundError(
                f"Provider {category}:{name} is not registered. "
                f"Available providers: {available or 'none'}."
            ) from exc

    def create(self, category: str, name: str, **options: Any) -> Any:
        """Instantiate a registered provider with its configured options."""
        implementation = self.get(category, name)
        try:
            return implementation(**options)
        except TypeError as exc:
            raise ProviderContractError(
                f"Could not instantiate provider {category}:{name} "
                f"with options {sorted(options)}: {exc}"
            ) from exc

    def list(self, category: str | None = None) -> dict[str, list[str]]:
        if category is not None:
            category = self._normalize(category)
            if category not in _PROVIDER_BASES:
                raise ProviderContractError(
                    f"Unknown provider category: {category!r}."
                )
            return {category: sorted(self._providers[category])}
        return {
            key: sorted(value)
            for key, value in self._providers.items()
        }


DEFAULT_REGISTRY = ProviderRegistry()


def register_provider(
    category: str,
    name: str,
    implementation: type | None = None,
    *,
    replace: bool = False,
):
    """Register directly or use as a class decorator."""
    def decorator(cls: type) -> type:
        DEFAULT_REGISTRY.register(
            category, name, cls, replace=replace
        )
        return cls

    return decorator(implementation) if implementation is not None else decorator
