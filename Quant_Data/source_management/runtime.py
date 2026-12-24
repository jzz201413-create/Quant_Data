"""Runtime enforcement for managed data-source providers.

Synchronous calls cannot be forcefully cancelled by Python. For methods that
explicitly accept ``timeout_seconds`` or ``timeout`` the configured timeout is
forwarded; otherwise elapsed time is measured and reported, but the call itself
cannot be interrupted. Retries and rate limiting are enforced here exactly once.
"""
from __future__ import annotations

import inspect
import threading
import time
from functools import wraps
from typing import Any

from providers.exceptions import ProviderContractError, ProviderError, ProviderNotConfiguredError, ProviderNotFoundError


class ProviderRuntimeError(RuntimeError):
    pass


class ManagedProvider:
    def __init__(self, provider: Any, policy: Any, *, source_id: str):
        self._provider = provider
        self._policy = policy
        self._source_id = source_id
        self._rate_lock = threading.Lock()
        self._next_call = 0.0

    def __getattr__(self, name: str):
        value = getattr(self._provider, name)
        if not callable(value) or name.startswith("_"):
            return value

        @wraps(value)
        def invoke(*args, **kwargs):
            rate = self._policy.rate_limit_per_second
            if rate:
                with self._rate_lock:
                    now = time.monotonic()
                    wait = max(0.0, self._next_call - now)
                    if wait:
                        time.sleep(wait)
                    self._next_call = max(now, self._next_call) + 1.0 / rate

            try:
                signature = inspect.signature(value)
                parameters = signature.parameters
            except (TypeError, ValueError):
                parameters = {}
            if "timeout_seconds" in parameters and "timeout_seconds" not in kwargs:
                kwargs["timeout_seconds"] = self._policy.timeout_seconds
            elif "timeout" in parameters and "timeout" not in kwargs:
                kwargs["timeout"] = self._policy.timeout_seconds

            attempts = self._policy.max_retries + 1
            started = time.monotonic()
            for attempt in range(attempts):
                try:
                    result = value(*args, **kwargs)
                    elapsed = time.monotonic() - started
                    if elapsed > self._policy.timeout_seconds and not ({"timeout", "timeout_seconds"} & set(parameters)):
                        # Do not claim cancellation: surface a timeout after the
                        # blocking provider returns, so callers can classify it.
                        raise TimeoutError(
                            f"Provider {self._source_id!r} call {name} took {elapsed:.3f}s, "
                            f"exceeding configured {self._policy.timeout_seconds:.3f}s (not interruptible)."
                        )
                    return result
                except (ProviderContractError, ProviderNotConfiguredError, ProviderNotFoundError, TypeError, ValueError):
                    raise
                except Exception as exc:
                    retryable = isinstance(exc, (OSError, TimeoutError, ConnectionError, ProviderError))
                    if not retryable or attempt + 1 >= attempts:
                        raise
                    time.sleep(self._policy.retry_backoff_seconds * (2 ** attempt))
            raise AssertionError("unreachable")
        return invoke

    def __repr__(self) -> str:
        return f"ManagedProvider(source_id={self._source_id!r}, provider={self._provider!r})"


def apply_runtime_policy(provider: Any, policy: Any, *, source_id: str) -> Any:
    """Instrument public provider methods in place, preserving concrete type identity."""
    if getattr(provider, "_quant_data_runtime_policy_applied", False):
        return provider
    proxy = ManagedProvider(provider, policy, source_id=source_id)
    for name in dir(provider):
        if name.startswith("_"):
            continue
        try:
            member = getattr(provider, name)
        except Exception:
            continue
        if callable(member):
            try:
                setattr(provider, name, getattr(proxy, name))
            except (AttributeError, TypeError):
                raise ProviderRuntimeError(
                    f"Provider {source_id!r} does not allow runtime policy instrumentation for method {name!r}."
                )
    setattr(provider, "_quant_data_runtime_policy_applied", True)
    return provider
