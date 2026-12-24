"""Thread-safe target adapter registry."""
from __future__ import annotations

from .adapters import CsvTargetAdapter, ParquetTargetAdapter, QlibTargetAdapter, TargetAdapter
from .models import validate_target_id


class TargetNotFoundError(KeyError):
    pass


class TargetRegistry:
    def __init__(self, *, include_builtins: bool = True):
        self._adapters: dict[str, TargetAdapter] = {}
        if include_builtins:
            for adapter in (QlibTargetAdapter(), ParquetTargetAdapter(), CsvTargetAdapter()):
                self.register(adapter)

    def register(self, adapter: TargetAdapter, *, replace: bool = False) -> None:
        target_id = validate_target_id(adapter.target_id)
        if not callable(getattr(adapter, "convert", None)):
            raise TypeError("Target adapter must implement convert().")
        if target_id in self._adapters and not replace:
            raise ValueError(f"Target adapter {target_id!r} is already registered.")
        self._adapters[target_id] = adapter

    def get(self, target_id: str) -> TargetAdapter:
        target_id = validate_target_id(target_id)
        try:
            return self._adapters[target_id]
        except KeyError as exc:
            raise TargetNotFoundError(target_id) from exc

    def list_targets(self) -> list[dict[str, str]]:
        return [self._adapters[key].describe() for key in sorted(self._adapters)]


DEFAULT_TARGET_REGISTRY = TargetRegistry()
