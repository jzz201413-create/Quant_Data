"""Application service for the Data Source Management product module.

This service is intentionally UI/API agnostic. A future REST API or dashboard
should call this service rather than reading config.toml or provider internals.
"""
from __future__ import annotations

import os
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from providers.exceptions import ProviderNotFoundError
from providers.registry import DEFAULT_REGISTRY, ProviderRegistry

from .models import (
    SOURCE_CATEGORIES,
    DataSourceDefinition,
    SourceRuntimePolicy,
    SourceTestResult,
    validate_category,
    validate_source_id,
)
from .store import JsonSourceStore


class SourceManagementError(RuntimeError):
    """Base error for source-management operations."""


class SourceNotFoundError(SourceManagementError):
    pass


class SourceCredentialError(SourceManagementError):
    pass


class SourceInUseError(SourceManagementError):
    pass


_SECRET_OPTION_RE = re.compile(
    r"(^|_)(api_?key|token|secret|password|passwd|authorization|access_?key|private_?key)(_|$)",
    re.IGNORECASE,
)


def _validate_plain_options(options: dict[str, Any] | None) -> dict[str, Any]:
    result = dict(options or {})
    forbidden: list[str] = []

    def inspect(value: Any, prefix: str = "") -> None:
        if not isinstance(value, dict):
            return
        for key, nested in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if _SECRET_OPTION_RE.search(str(key)):
                forbidden.append(path)
            inspect(nested, path)

    inspect(result)
    if forbidden:
        raise ValueError(
            f"Sensitive option values cannot be stored in plain options: {sorted(forbidden)}. "
            "Use credential_env to reference environment variables instead."
        )
    return result


class DataSourceManager:
    """CRUD, provider catalog, credential resolution and provider construction."""

    def __init__(
        self,
        store_path: str | Path | None = None,
        *,
        registry: ProviderRegistry = DEFAULT_REGISTRY,
        settings: Any | None = None,
        bootstrap: bool = True,
    ):
        if store_path is None:
            try:
                import config
                root = config.PROJECT_ROOT
                settings = settings or config.SETTINGS
            except ImportError:
                root = Path.cwd()
            store_path = Path(root) / "Config" / "data_sources.json"
        self.store = JsonSourceStore(store_path)
        self.registry = registry
        self.settings = settings
        if bootstrap:
            self._bootstrap_legacy_settings()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _bootstrap_legacy_settings(self) -> None:
        """Import current config.toml source selections once, without overwriting user data."""
        payload = self.store.read()
        if payload["sources"] or self.settings is None:
            return
        records = []
        for category in SOURCE_CATEGORIES:
            configured = getattr(getattr(self.settings, "sources", None), category, None)
            if configured is None:
                continue
            provider = str(getattr(configured, "provider", "")).strip().lower()
            if not provider:
                continue
            options = dict(getattr(configured, "options", {}) or {})
            credential_env = {}
            for key in list(options):
                if _SECRET_OPTION_RE.search(str(key)):
                    env_name = f"QUANT_DATA_{category}_{provider}_{key}".upper()
                    credential_env[str(key)] = env_name
                    options.pop(key)
            source_id = f"legacy-{category}-{provider}".replace("_", "-")
            records.append(DataSourceDefinition(
                source_id=source_id,
                name=f"Default {category.title()} ({provider})",
                category=category,
                provider=provider,
                enabled=True,
                is_default=True,
                options=options,
                credential_env=credential_env,
                description="Migrated from config.toml; any sensitive option was replaced by an environment-variable reference and must be configured before use.",
            ).to_dict())
        if records:
            self.store.update(lambda current: current if current["sources"] else {**current, "sources": records})

    def list_sources(self, *, category: str | None = None, enabled_only: bool = False) -> list[dict[str, Any]]:
        category = validate_category(category) if category is not None else None
        records = [DataSourceDefinition.from_dict(item) for item in self.store.read()["sources"]]
        records = [x for x in records if (category is None or x.category == category) and (not enabled_only or x.enabled)]
        records.sort(key=lambda x: (x.category, not x.is_default, x.name.casefold(), x.source_id))
        return [x.public_dict() for x in records]

    def get_source(self, source_id: str) -> dict[str, Any]:
        source = self._get_definition(source_id)
        return source.public_dict()

    def _get_definition(self, source_id: str) -> DataSourceDefinition:
        source_id = validate_source_id(source_id)
        for item in self.store.read()["sources"]:
            if item.get("source_id") == source_id:
                return DataSourceDefinition.from_dict(item)
        raise SourceNotFoundError(f"Data source {source_id!r} was not found.")

    def list_provider_catalog(self) -> list[dict[str, Any]]:
        catalog: list[dict[str, Any]] = []
        for category, names in self.registry.list().items():
            for name in names:
                implementation = self.registry.get(category, name)
                catalog.append({
                    "category": category,
                    "provider": name,
                    "implementation": f"{implementation.__module__}.{implementation.__name__}",
                    "description": (implementation.__doc__ or "").strip().split("\n")[0],
                    "supports_live_probe": callable(getattr(implementation, "test_connection", None)),
                    "availability": "REGISTERED",
                })
        return catalog

    def create_source(
        self,
        *,
        name: str,
        category: str,
        provider: str,
        source_id: str | None = None,
        options: dict[str, Any] | None = None,
        credential_env: dict[str, str] | None = None,
        runtime: dict[str, Any] | SourceRuntimePolicy | None = None,
        enabled: bool = True,
        is_default: bool = False,
        tags: list[str] | tuple[str, ...] = (),
        description: str = "",
    ) -> dict[str, Any]:
        category = validate_category(category)
        provider = str(provider).strip().lower()
        self.registry.get(category, provider)  # fail early for uninstalled adapters
        source_id = validate_source_id(source_id or f"src-{uuid4().hex[:12]}")
        definition = DataSourceDefinition(
            source_id=source_id, name=name, category=category, provider=provider,
            enabled=bool(enabled), is_default=bool(is_default), options=_validate_plain_options(options),
            credential_env=dict(credential_env or {}),
            runtime=runtime if isinstance(runtime, SourceRuntimePolicy) else SourceRuntimePolicy.from_dict(runtime),
            tags=tuple(tags), description=description,
        )

        def mutate(payload):
            if any(x.get("source_id") == source_id for x in payload["sources"]):
                raise SourceManagementError(f"Data source {source_id!r} already exists.")
            if definition.is_default and not definition.enabled:
                raise ValueError("A disabled source cannot be the default source.")
            if definition.is_default:
                for item in payload["sources"]:
                    if item.get("category") == category:
                        item["is_default"] = False
            payload["sources"].append(definition.to_dict())
            return payload

        self.store.update(mutate)
        return self.get_source(source_id)

    def update_source(self, source_id: str, **changes: Any) -> dict[str, Any]:
        source_id = validate_source_id(source_id)
        allowed = {"name", "enabled", "options", "credential_env", "runtime", "tags", "description", "is_default"}
        unknown = set(changes) - allowed
        if unknown:
            raise ValueError(f"Unsupported source fields: {sorted(unknown)}")
        changes = dict(changes)
        if "runtime" in changes and not isinstance(changes["runtime"], SourceRuntimePolicy):
            changes["runtime"] = SourceRuntimePolicy.from_dict(changes["runtime"])
        if "options" in changes:
            changes["options"] = _validate_plain_options(changes["options"])
        if "credential_env" in changes:
            from .models import validate_env_mapping
            changes["credential_env"] = validate_env_mapping(changes["credential_env"])
        if "tags" in changes:
            changes["tags"] = tuple(changes["tags"])

        def mutate(payload):
            current_item = next((x for x in payload["sources"] if x.get("source_id") == source_id), None)
            if current_item is None:
                raise SourceNotFoundError(f"Data source {source_id!r} was not found.")
            current = DataSourceDefinition.from_dict(current_item)
            updated = replace(current, **changes, updated_at=self._now())
            if updated.is_default and not updated.enabled:
                raise ValueError("A disabled source cannot be the default source.")
            if updated.is_default:
                for other in payload["sources"]:
                    if other.get("category") == updated.category:
                        other["is_default"] = False
            current_item.clear()
            current_item.update(updated.to_dict())
            return payload

        self.store.update(mutate)
        return self.get_source(source_id)

    def set_default(self, source_id: str) -> dict[str, Any]:
        source = self._get_definition(source_id)
        if not source.enabled:
            raise ValueError("A disabled source cannot be activated as default.")

        def mutate(payload):
            found = False
            for item in payload["sources"]:
                if item.get("category") == source.category:
                    if item.get("source_id") == source_id:
                        if not item.get("enabled", True):
                            raise ValueError("A disabled source cannot be activated as default.")
                        found = True
                    item["is_default"] = item.get("source_id") == source_id
            if not found:
                raise SourceNotFoundError(source_id)
            return payload

        self.store.update(mutate)
        return self.get_source(source_id)

    def delete_source(self, source_id: str, *, allow_default: bool = False) -> None:
        source = self._get_definition(source_id)
        if source.is_default and not allow_default:
            raise SourceInUseError("Cannot delete the default source. Set another source as default first, or pass allow_default=True.")

        def mutate(payload):
            target = next((x for x in payload["sources"] if x.get("source_id") == source_id), None)
            if target is None:
                raise SourceNotFoundError(source_id)
            if target.get("is_default") and not allow_default:
                raise SourceInUseError("Cannot delete the default source. Set another source as default first, or pass allow_default=True.")
            before = len(payload["sources"])
            payload["sources"] = [x for x in payload["sources"] if x.get("source_id") != source_id]
            if len(payload["sources"]) == before:
                raise SourceNotFoundError(source_id)
            return payload

        self.store.update(mutate)

    def get_default_source(self, category: str) -> dict[str, Any]:
        category = validate_category(category)
        for item in self.store.read()["sources"]:
            source = DataSourceDefinition.from_dict(item)
            if source.category == category and source.is_default and source.enabled:
                return source.public_dict()
        raise SourceNotFoundError(f"No enabled default source configured for category {category!r}.")

    def _resolve_options(self, source: DataSourceDefinition) -> dict[str, Any]:
        options = dict(source.options)
        for option_name, env_name in source.credential_env.items():
            value = os.getenv(env_name)
            if value is None or value == "":
                raise SourceCredentialError(
                    f"Credential environment variable {env_name!r} for option {option_name!r} is not set."
                )
            if option_name in options:
                raise SourceCredentialError(
                    f"Credential option {option_name!r} conflicts with a plain-text option. Remove it from options."
                )
            options[option_name] = value
        return options

    def create_provider(self, source_id: str):
        source = self._get_definition(source_id)
        if not source.enabled:
            raise SourceManagementError(f"Data source {source_id!r} is disabled.")
        try:
            provider = self.registry.create(source.category, source.provider, **self._resolve_options(source))
            from .runtime import apply_runtime_policy
            return apply_runtime_policy(provider, source.runtime, source_id=source.source_id)
        except TypeError as exc:
            raise SourceManagementError(f"Provider initialization failed for {source_id!r}: {exc}") from exc

    def create_default_provider(self, category: str):
        source = self.get_default_source(category)
        return self.create_provider(source["source_id"])

    def test_source(self, source_id: str) -> dict[str, Any]:
        source = self._get_definition(source_id)
        try:
            instance = self.create_provider(source_id)
            probe = getattr(instance, "test_connection", None)
            if callable(probe):
                result = probe()
                if isinstance(result, dict):
                    live_probe = bool(result.get("live_probe_performed", True))
                    ok = bool(result.get("ok", False))
                    return SourceTestResult(
                        source_id=source_id,
                        status=("READY" if live_probe else "INITIALIZED") if ok else "FAILED",
                        message=str(result.get("message", "Provider probe completed.")),
                        live_probe_performed=live_probe,
                        details={k: v for k, v in result.items() if k not in {"secret", "token", "api_key"}},
                    ).to_dict()
                ok = bool(result)
                return SourceTestResult(source_id, "READY" if ok else "FAILED", "Provider live probe completed.", live_probe_performed=True).to_dict()
            return SourceTestResult(
                source_id=source_id,
                status="INITIALIZED",
                message="Provider configuration and initialization succeeded. This adapter does not implement a live connectivity probe.",
                live_probe_performed=False,
                details={"provider": source.provider, "category": source.category},
            ).to_dict()
        except Exception as exc:
            message = str(exc)
            for env_name in source.credential_env.values():
                secret_value = os.getenv(env_name)
                if secret_value:
                    message = message.replace(secret_value, "[REDACTED]")
            return SourceTestResult(
                source_id=source_id,
                status="FAILED",
                message=f"{type(exc).__name__}: {message}",
                live_probe_performed=False,
                details={"provider": source.provider, "category": source.category},
            ).to_dict()

    def export_configuration(self) -> dict[str, Any]:
        """Export portable source definitions; credential values are never included."""
        return {"schema_version": 1, "sources": self.list_sources()}

    def import_configuration(self, payload: dict[str, Any], *, replace_existing: bool = False) -> dict[str, int]:
        if payload.get("schema_version") != 1 or not isinstance(payload.get("sources"), list):
            raise ValueError("Invalid source configuration export.")
        imported = 0
        skipped = 0
        for item in payload["sources"]:
            definition = DataSourceDefinition.from_dict(item)
            try:
                self.registry.get(definition.category, definition.provider)
            except ProviderNotFoundError:
                raise
            existing_ids = {x["source_id"] for x in self.store.read()["sources"]}
            if definition.source_id in existing_ids and not replace_existing:
                skipped += 1
                continue
            if definition.source_id in existing_ids:
                self.update_source(
                    definition.source_id,
                    name=definition.name, enabled=definition.enabled,
                    options=definition.options, credential_env=definition.credential_env,
                    runtime=definition.runtime, tags=definition.tags,
                    description=definition.description, is_default=definition.is_default,
                )
            else:
                self.create_source(
                    source_id=definition.source_id, name=definition.name,
                    category=definition.category, provider=definition.provider,
                    options=definition.options, credential_env=definition.credential_env,
                    runtime=definition.runtime, enabled=definition.enabled,
                    is_default=definition.is_default, tags=definition.tags,
                    description=definition.description,
                )
            imported += 1
        return {"imported": imported, "skipped": skipped}


_DEFAULT_MANAGER: DataSourceManager | None = None


def get_default_manager() -> DataSourceManager:
    global _DEFAULT_MANAGER
    if _DEFAULT_MANAGER is None:
        _DEFAULT_MANAGER = DataSourceManager()
    return _DEFAULT_MANAGER
