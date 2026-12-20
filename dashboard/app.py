"""FastAPI application exposing P01/P02 to the local dashboard."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import providers  # noqa: F401 - registers built-in provider adapters
import config
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from output_management import OutputManager, OutputRequest
from source_management import DataSourceManager
from .jobs import ConversionJobManager
from universe_management import UniverseManager


class SourceCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    category: str
    provider: str
    enabled: bool = True
    is_default: bool = False
    options: dict[str, Any] = Field(default_factory=dict)
    credential_env: dict[str, str] = Field(default_factory=dict)
    runtime: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    description: str = ""


class SourceUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    enabled: bool | None = None
    is_default: bool | None = None
    options: dict[str, Any] | None = None
    credential_env: dict[str, str] | None = None
    runtime: dict[str, Any] | None = None
    tags: list[str] | None = None
    description: str | None = None


class SourceImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payload: dict[str, Any]
    replace_existing: bool = False


class CollectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbols: list[str] = Field(default_factory=list, max_length=2000)
    pool_id: str | None = None
    snapshot_id: str | None = None
    start_date: str
    end_date: str
    adjustment: str = "raw"
    strategy_code: int = Field(default=1, ge=1, le=2)
    delay: float = Field(default=0.5, ge=0, le=60)


class UniversePreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pool_id: str


class CustomUniverseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    symbols: list[str] = Field(min_length=1, max_length=2000)


class CustomUniverseUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    symbols: list[str] | None = Field(default=None, min_length=1, max_length=2000)


class ConversionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_id: str
    source_dir: str = Field(min_length=1)
    adjustment: str = "raw"
    output_path: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    overwrite: bool = False


def create_app(
    *,
    source_manager: DataSourceManager | None = None,
    output_manager: OutputManager | None = None,
    job_manager: ConversionJobManager | None = None,
    universe_manager: UniverseManager | None = None,
) -> FastAPI:
    sources = source_manager or DataSourceManager()
    outputs = output_manager or OutputManager()
    jobs = job_manager or ConversionJobManager(store_path=Path(config.PROJECT_ROOT) / "Config" / "dashboard_jobs.json")
    universes = universe_manager or UniverseManager(store_path=Path(config.PROJECT_ROOT) / "Config" / "universes.json")

    app = FastAPI(
        title="Quant_Data Dashboard API",
        version="1.0.0",
        description="Local management API for data sources and output datasets.",
    )
    app.state.source_manager = sources
    app.state.output_manager = outputs
    app.state.job_manager = jobs
    app.state.universe_manager = universes

    static_dir = Path(__file__).with_name("static")
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard_index():
        return FileResponse(static_dir / "index.html")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "service": "Quant_Data Dashboard", "version": "1.0.0"}

    # P01: source management
    @app.get("/api/sources/catalog")
    def source_catalog():
        return {"items": sources.list_provider_catalog()}

    @app.get("/api/sources")
    def list_sources(category: str | None = None, enabled_only: bool = False):
        try:
            return {"items": sources.list_sources(category=category, enabled_only=enabled_only)}
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/sources", status_code=201)
    def create_source(body: SourceCreateBody):
        try:
            return sources.create_source(**body.model_dump())
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/sources/export")
    def export_sources():
        return sources.export_configuration()

    @app.get("/api/sources/{source_id}")
    def get_source(source_id: str):
        try:
            return sources.get_source(source_id)
        except Exception as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.patch("/api/sources/{source_id}")
    def update_source(source_id: str, body: SourceUpdateBody):
        changes = {key: value for key, value in body.model_dump().items() if value is not None}
        try:
            return sources.update_source(source_id, **changes)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/sources/{source_id}/default")
    def set_default_source(source_id: str):
        try:
            return sources.set_default(source_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/sources/{source_id}/test")
    def test_source(source_id: str):
        try:
            return sources.test_source(source_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/sources/{source_id}", status_code=204)
    def delete_source(source_id: str, allow_default: bool = False):
        try:
            sources.delete_source(source_id, allow_default=allow_default)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc
        return None

    @app.post("/api/sources/import")
    def import_sources(body: SourceImportBody):
        try:
            return sources.import_configuration(body.payload, replace_existing=body.replace_existing)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    # P05: preset and user-managed security universes.
    @app.get("/api/universes")
    def list_universes():
        return universes.catalog()

    @app.post("/api/universes/preview")
    def preview_universe(body: UniversePreviewBody):
        try:
            snapshot = universes.resolve(body.pool_id)
            return {k: v for k, v in snapshot.items() if k != "symbols"} | {"symbols": snapshot["symbols"][:200], "truncated": len(snapshot["symbols"]) > 200}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/universes/custom", status_code=201)
    def create_custom_universe(body: CustomUniverseBody):
        try: return universes.create_custom(body.name, body.symbols)
        except Exception as exc: raise HTTPException(400, str(exc)) from exc

    @app.get("/api/universes/custom/{pool_id}")
    def get_custom_universe(pool_id: str):
        try: return universes.get_custom(pool_id)
        except KeyError as exc: raise HTTPException(404, str(exc)) from exc

    @app.patch("/api/universes/custom/{pool_id}")
    def update_custom_universe(pool_id: str, body: CustomUniverseUpdateBody):
        try: return universes.update_custom(pool_id, name=body.name, symbols=body.symbols)
        except KeyError as exc: raise HTTPException(404, str(exc)) from exc
        except Exception as exc: raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/universes/custom/{pool_id}", status_code=204)
    def delete_custom_universe(pool_id: str):
        try: universes.delete_custom(pool_id)
        except KeyError as exc: raise HTTPException(404, str(exc)) from exc
        return None

    @app.get("/api/universes/snapshots/{snapshot_id}")
    def get_universe_snapshot(snapshot_id: str):
        try: return universes.get_snapshot(snapshot_id)
        except KeyError as exc: raise HTTPException(404, str(exc)) from exc

    # P04: market-data collection through the existing Collector service.
    @app.post("/api/collections", status_code=202)
    def submit_collection(body: CollectionBody):
        from datetime import date
        import universe

        try:
            start = date.fromisoformat(body.start_date)
            end = date.fromisoformat(body.end_date)
            if start > end:
                raise ValueError("开始日期不能晚于结束日期。")
            if body.adjustment not in {"raw", "qfq", "hfq"}:
                raise ValueError("复权方式必须是 raw、qfq 或 hfq。")
            snapshot = None
            if body.snapshot_id:
                snapshot = universes.get_snapshot(body.snapshot_id)
            elif body.pool_id:
                snapshot = universes.resolve(body.pool_id)
            if snapshot is not None:
                stocks = [dict(item) for item in snapshot["symbols"]]
            else:
                normalized = {}
                for raw_symbol in body.symbols:
                    symbol = universe.normalize_symbol(raw_symbol)
                    if not symbol:
                        raise ValueError(f"无效股票代码：{raw_symbol!r}")
                    normalized[symbol] = {"symbol": symbol, "name": "", "exchange": universe.get_exchange(symbol)}
                if not normalized:
                    raise ValueError("请选择预设/自定义股票池，或至少输入一个股票代码。")
                stocks = list(normalized.values())
            if not stocks:
                raise ValueError("股票池解析结果为空。")
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

        def run_collection():
            import collector
            return collector.collect_stocks(
                stocks=stocks,
                research_start=start,
                research_end=end,
                adjust=body.adjustment,
                strategy_code=body.strategy_code,
                delay=body.delay,
            )

        return jobs.submit(
            run_collection,
            summary={
                "kind": "DATA_COLLECTION",
                "symbols_count": len(stocks),
                "symbols_preview": [item["symbol"] for item in stocks[:10]],
                "universe_snapshot_id": snapshot["snapshot_id"] if snapshot else None,
                "universe_pool_id": snapshot["pool_id"] if snapshot else None,
                "universe_provider": snapshot["provider"] if snapshot else "manual_symbols",
                "universe_as_of": snapshot["as_of"] if snapshot else None,
                "start_date": body.start_date,
                "end_date": body.end_date,
                "adjustment": body.adjustment,
                "strategy_code": body.strategy_code,
            },
            kind="DATA_COLLECTION",
        )

    # P02: target catalog, conversion jobs, dataset management
    @app.get("/api/outputs/targets")
    def list_targets():
        return {"items": outputs.list_targets()}

    @app.post("/api/outputs/conversions", status_code=202)
    def submit_conversion(body: ConversionBody):
        try:
            request = OutputRequest(**body.model_dump())
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc
        job = jobs.submit(
            lambda: outputs.convert(request),
            summary={"target_id": request.target_id, "source_dir": request.source_dir, "adjustment": request.adjustment},
        )
        return job

    @app.get("/api/outputs/datasets")
    def list_datasets(target_id: str | None = None):
        return {"items": outputs.list_datasets(target_id=target_id)}

    @app.get("/api/outputs/datasets/{dataset_id}")
    def get_dataset(dataset_id: str):
        try:
            return outputs.get_dataset(dataset_id)
        except Exception as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/outputs/datasets/{dataset_id}/verify")
    def verify_dataset(dataset_id: str):
        try:
            return outputs.verify_dataset(dataset_id)
        except Exception as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/jobs")
    def list_jobs(limit: int = Query(default=100, ge=1, le=500)):
        return {"items": jobs.list(limit=limit)}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str):
        try:
            return jobs.get(job_id)
        except KeyError as exc:
            raise HTTPException(404, f"Job {job_id!r} was not found.") from exc

    return app


app = create_app()
