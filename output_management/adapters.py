"""Built-in output target adapters and the adapter extension contract."""
from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .models import TargetConversionResult


class TargetAdapterError(RuntimeError):
    pass


class TargetAdapter(ABC):
    target_id: str
    display_name: str
    description: str

    @abstractmethod
    def convert(
        self,
        source_dir: Path,
        destination: Path,
        *,
        adjustment: str,
        options: dict[str, Any],
    ) -> TargetConversionResult:
        """Convert canonical source files into a target dataset directory."""

    def describe(self) -> dict[str, str]:
        return {
            "target_id": self.target_id,
            "display_name": self.display_name,
            "description": self.description,
        }


class ParquetTargetAdapter(TargetAdapter):
    target_id = "parquet"
    display_name = "Parquet"
    description = "Copy canonical per-instrument Parquet files into a portable dataset directory."

    def convert(self, source_dir: Path, destination: Path, *, adjustment: str, options: dict[str, Any]) -> TargetConversionResult:
        files = sorted(source_dir.glob("*.parquet"))
        if not files:
            raise TargetAdapterError(f"No Parquet files found in {source_dir}")
        destination.mkdir(parents=True, exist_ok=False)
        for source in files:
            shutil.copy2(source, destination / source.name)
        return TargetConversionResult(self.target_id, "CONVERTED", len(files), metadata={"layout": "flat_per_instrument_parquet", "adjustment": adjustment})


class CsvTargetAdapter(TargetAdapter):
    target_id = "csv"
    display_name = "CSV"
    description = "Export each canonical Parquet instrument file as an individual UTF-8 CSV file."

    def convert(self, source_dir: Path, destination: Path, *, adjustment: str, options: dict[str, Any]) -> TargetConversionResult:
        try:
            import pandas as pd
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise TargetAdapterError("CSV export requires pandas and a Parquet engine (pyarrow or fastparquet).") from exc
        files = sorted(source_dir.glob("*.parquet"))
        if not files:
            raise TargetAdapterError(f"No Parquet files found in {source_dir}")
        destination.mkdir(parents=True, exist_ok=False)
        total_rows = 0
        for source in files:
            frame = pd.read_parquet(source)
            if frame.empty:
                raise TargetAdapterError(f"Cannot export empty Parquet file: {source.name}")
            frame.to_csv(destination / f"{source.stem}.csv", index=False, encoding="utf-8-sig")
            total_rows += len(frame)
        return TargetConversionResult(self.target_id, "CONVERTED", len(files), rows=total_rows, instruments=len(files), metadata={"encoding": "utf-8-sig", "layout": "one_csv_per_instrument", "adjustment": adjustment})


class QlibTargetAdapter(TargetAdapter):
    target_id = "qlib"
    display_name = "Qlib"
    description = "Convert canonical daily A-share Parquet data into Qlib native provider binaries."

    def convert(self, source_dir: Path, destination: Path, *, adjustment: str, options: dict[str, Any]) -> TargetConversionResult:
        try:
            from qlib_converter import convert_source
        except ImportError as exc:  # pragma: no cover - import environment dependent
            raise TargetAdapterError(f"Qlib converter is unavailable: {exc}") from exc
        layer = {"raw": "bfq", "qfq": "qfq", "hfq": "hfq"}[adjustment]
        try:
            result = convert_source(source_dir, destination, layer, force=bool(options.get("force", False)))
        except Exception as exc:
            raise TargetAdapterError(f"Qlib conversion failed: {exc}") from exc
        manifest_path = destination / ".qlib_converter_manifest.json"
        if not manifest_path.is_file():
            raise TargetAdapterError("Qlib converter did not produce its required manifest.")
        import json
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = sum(1 for path in destination.rglob("*") if path.is_file())
        return TargetConversionResult(
            self.target_id,
            "SKIPPED" if getattr(result, "status", "") == "skipped" else "CONVERTED",
            files,
            rows=int(manifest.get("rows", 0)),
            instruments=int(manifest.get("source_files", 0)),
            dates=int(manifest.get("calendar_days", 0)),
            metadata={"layer": layer, "converter_manifest": ".qlib_converter_manifest.json"},
        )
