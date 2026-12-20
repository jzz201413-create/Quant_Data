"""Quant_Data output-format management public API."""
from .adapters import (
    CsvTargetAdapter,
    ParquetTargetAdapter,
    QlibTargetAdapter,
    TargetAdapter,
    TargetAdapterError,
)
from .models import OutputDatasetRecord, OutputRequest, TargetConversionResult, normalize_adjustment
from .registry import DEFAULT_TARGET_REGISTRY, TargetNotFoundError, TargetRegistry
from .service import OutputManagementError, OutputManager, OutputPathError

__all__ = [
    "CsvTargetAdapter", "ParquetTargetAdapter", "QlibTargetAdapter",
    "TargetAdapter", "TargetAdapterError", "OutputDatasetRecord",
    "OutputRequest", "TargetConversionResult", "normalize_adjustment",
    "DEFAULT_TARGET_REGISTRY", "TargetNotFoundError", "TargetRegistry",
    "OutputManagementError", "OutputManager", "OutputPathError",
]
