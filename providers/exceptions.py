"""Provider-specific exceptions."""


class ProviderError(RuntimeError):
    """Base exception for provider failures."""


class ProviderNotConfiguredError(ProviderError):
    """Raised when a requested provider has no configuration."""


class ProviderNotFoundError(ProviderError):
    """Raised when a configured provider implementation is unavailable."""


class ProviderContractError(ProviderError):
    """Raised when a provider violates its declared data contract."""
