# Quant_Data — Data Source Management

## Purpose

The first product module manages external data-source profiles independently of
collection, transformation and dashboard code. It provides a stable application
service for a future REST API / visualization panel.

## Current capabilities

- Provider catalog discovery from the existing typed `ProviderRegistry`.
- Multiple named source profiles per category (`market`, `universe`, `calendar`, `metadata`).
- Create, read, update, delete, enable/disable and set-default operations.
- Exactly one default source per category when one is selected.
- Per-source options and runtime policy (timeout, retries, backoff, rate limit).
- Credential references through environment-variable names; secret values are
  resolved only at provider construction and are never written to JSON or API output.
- Provider initialization checks, plus optional live probes when an adapter
  implements `test_connection()`.
- Portable JSON export/import of source profiles.
- Atomic JSON writes and cross-process locking.
- One-time bootstrap from the existing `config.toml` source settings.
- Backwards-compatible integration: when `Config/data_sources.json` exists,
  `providers.factory.create_provider()` uses the managed default profile;
  otherwise it continues to use `config.toml`.

## Persistence

Default store: `Config/data_sources.json` relative to `PROJECT_ROOT`.
Lock files: `Config/.source_locks/`.

The JSON store contains provider options, credential environment-variable
references, and operational policies. It never contains resolved credentials.
Do not put API keys, passwords, tokens or private certificates directly in
`options`; use `credential_env`, for example:

```python
manager.create_source(
    name="Tushare primary",
    category="market",
    provider="tushare",
    credential_env={"token": "QUANT_DATA_TUSHARE_TOKEN"},
)
```

The provider must already be registered. A Tushare implementation is not
included in this module; this example illustrates the extension contract only.

## Basic use

```python
from source_management import DataSourceManager

manager = DataSourceManager()
print(manager.list_provider_catalog())
print(manager.list_sources())

source = manager.create_source(
    name="AKShare daily market",
    category="market",
    provider="akshare",
    options={"api": "stock_zh_a_hist_tx", "period": "daily"},
)
manager.set_default(source["source_id"])
result = manager.test_source(source["source_id"])
print(result)
```

`INITIALIZED` means provider construction and configuration validation passed;
it does **not** claim a live network request succeeded. A source is reported as
`READY` after an adapter's explicit live `test_connection()` probe succeeds.

## Extension contract

A new adapter must implement the relevant interface in `providers.base`, be
registered in `ProviderRegistry`, and accept its configured constructor options.
An adapter may optionally implement:

```python
def test_connection(self) -> dict:
    return {"ok": True, "message": "Remote endpoint reachable"}
```

The future dashboard should call `DataSourceManager` methods through an API
layer. It should not read or mutate `data_sources.json` directly.

## Boundaries

- This module manages source definitions and constructs provider instances.
- It does not implement new vendor integrations by merely adding a profile.
- It does not claim runtime enforcement of per-source timeout/retry/rate-limit
  policies by legacy collectors; those policies are persisted as the contract
  for the source-aware execution client to enforce.
- It does not contain the visualization panel or output-format management.
