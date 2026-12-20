# P02 — Data Output Management

P02 provides a UI/API-agnostic service for converting canonical per-instrument Parquet datasets into registered target datasets.

## Built-in targets

- `qlib`: uses the existing Qlib native binary converter; currently daily A-share data.
- `parquet`: portable copy of canonical Parquet files.
- `csv`: one UTF-8 CSV file per instrument.

## Public API

```python
from output_management import OutputManager, OutputRequest

manager = OutputManager()
print(manager.list_targets())
record = manager.convert(OutputRequest(
    target_id="qlib",
    source_dir="Data/Raw/Stock_Daily",
    adjustment="raw",
    output_path="qlib/raw-v1",
))
print(manager.verify_dataset(record["dataset_id"]))
```

`OutputManager` is the application boundary. The dashboard/API should call it rather than importing adapter implementations.

## Adding a target plugin

Implement `TargetAdapter` with `target_id`, `display_name`, `description`, and `convert(source_dir, destination, adjustment=..., options=...) -> TargetConversionResult`, then register it in a `TargetRegistry`.

```python
registry.register(MyFrameworkAdapter())
manager = OutputManager(registry=registry)
```

Adapters must create the provided staging directory and must not write outside it. They should validate their own target format before returning.

## Persistence and safety

- Output records are stored in `Config/output_datasets.json`.
- Registry updates use the project's cross-process `ResourceLockManager` and atomic replacement.
- Outputs are restricted to the configured output root (default `Exports/`).
- Source and output directories cannot overlap.
- Existing output paths require explicit `overwrite=True`; replacement uses a backup-and-rollback rename sequence.
- `.quant_data_output.json` records target, adjustment and source/output fingerprints.
- `verify_dataset()` recomputes the registered output fingerprint.
- Credentials are not accepted or stored by this module.

## Scope

P02 manages target-format conversion and output dataset registration. It does not implement a remote job queue, REST API, dashboard, arbitrary source schemas, intraday Qlib support, or automatic deletion of datasets. New formats require an adapter plugin; registering a name alone does not create framework compatibility.
