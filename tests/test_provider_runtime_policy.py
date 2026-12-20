from __future__ import annotations

import time

from source_management.models import SourceRuntimePolicy
from source_management.runtime import apply_runtime_policy


class FlakyProvider:
    provider_name = "fake"

    def __init__(self):
        self.calls = 0

    def fetch(self):
        self.calls += 1
        if self.calls < 3:
            raise OSError("temporary transport failure")
        return "ok"


def test_runtime_policy_retries_transient_provider_errors(monkeypatch):
    provider = FlakyProvider()
    monkeypatch.setattr(time, "sleep", lambda _: None)
    managed = apply_runtime_policy(
        provider,
        SourceRuntimePolicy(max_retries=2, retry_backoff_seconds=0),
        source_id="fake-source",
    )
    assert managed is provider
    assert managed.fetch() == "ok"
    assert managed.calls == 3


def test_runtime_policy_does_not_retry_contract_errors(monkeypatch):
    from providers.exceptions import ProviderContractError

    class InvalidProvider:
        provider_name = "fake"

        def fetch(self):
            raise ProviderContractError("bad provider response")

    provider = InvalidProvider()
    monkeypatch.setattr(time, "sleep", lambda _: None)
    managed = apply_runtime_policy(
        provider,
        SourceRuntimePolicy(max_retries=4, retry_backoff_seconds=0),
        source_id="fake-source",
    )
    try:
        managed.fetch()
    except ProviderContractError:
        pass
    else:
        raise AssertionError("contract errors must not be retried or swallowed")
