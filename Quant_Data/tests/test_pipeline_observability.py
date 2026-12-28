import pytest

import pipeline
import run_registry
from .test_pipeline_end_to_end import pipeline_env


@pytest.fixture
def isolated_run_registry(tmp_path, monkeypatch):
    run_dir = tmp_path / "pipeline_runs"
    monkeypatch.setattr(run_registry, "get_default_run_dir", lambda: run_dir)
    return run_dir


def test_pipeline_run_and_stage_records_are_persisted(
    pipeline_env,
    isolated_run_registry,
):
    result = pipeline.run_pipeline(pipeline_env["request"])

    records = list(isolated_run_registry.glob("*.json"))
    assert len(records) == 1

    record = run_registry.load_run(records[0].stem)
    assert record is not None
    assert record["status"] == result["status"]
    assert record["finished_at"] is not None
    assert record["duration_seconds"] >= 0
    assert record["request"]["stock_count"] == 2
    assert record["request"]["allow_collect"] is False

    assert record["stages"]
    assert all(stage["status"] in {"SUCCESS", "FAILED"} for stage in record["stages"])
    assert all(stage["finished_at"] is not None for stage in record["stages"])
    assert all(stage["duration_seconds"] >= 0 for stage in record["stages"])
    assert any(stage["name"] == "数据覆盖审计" for stage in record["stages"])


def test_unhandled_stage_exception_is_recorded_and_reraised(
    pipeline_env,
    isolated_run_registry,
    monkeypatch,
):
    def raise_from_coverage(_request):
        raise RuntimeError("observability-test-error")

    monkeypatch.setattr(pipeline, "inspect_parquet", raise_from_coverage)

    with pytest.raises(RuntimeError, match="observability-test-error"):
        pipeline.run_pipeline(pipeline_env["request"])

    records = list(isolated_run_registry.glob("*.json"))
    assert len(records) == 1

    record = run_registry.load_run(records[0].stem)
    assert record["status"] == "FAILED"
    assert "observability-test-error" in record["error"]

    failed_stages = [
        stage for stage in record["stages"]
        if stage["status"] == "FAILED"
    ]
    assert len(failed_stages) == 1
    assert failed_stages[0]["name"] == "数据覆盖审计"
    assert "observability-test-error" in failed_stages[0]["error"]


def test_pipeline_validation_error_is_recorded(
    pipeline_env,
    isolated_run_registry,
):
    request = pipeline_env["request"]
    invalid_request = pipeline.PipelineRequest(
        stocks=request.stocks,
        start_date=request.end_date,
        end_date=request.start_date,
        adjust=request.adjust,
    )

    with pytest.raises(ValueError, match="开始日期不能晚于结束日期"):
        pipeline.run_pipeline(invalid_request)

    records = list(isolated_run_registry.glob("*.json"))
    assert len(records) == 1
    record = run_registry.load_run(records[0].stem)
    assert record["status"] == "FAILED"
    assert "开始日期不能晚于结束日期" in record["error"]
    assert record["stages"] == []
