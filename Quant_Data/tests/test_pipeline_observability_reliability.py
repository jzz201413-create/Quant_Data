import json

import pytest

import pipeline
import run_registry
from .test_pipeline_end_to_end import pipeline_env


@pytest.fixture
def isolated_run_registry(tmp_path, monkeypatch):
    """将运行记录目录隔离到当前测试的临时目录。"""
    run_dir = tmp_path / "pipeline_runs"
    monkeypatch.setattr(run_registry, "get_default_run_dir", lambda: run_dir)
    return run_dir


def _records(run_dir):
    return sorted(run_dir.glob("*.json")) if run_dir.exists() else []


def _load_all(run_dir):
    return [
        run_registry.load_run(path.stem, run_dir=run_dir)
        for path in _records(run_dir)
    ]


def test_consecutive_runs_have_independent_records_and_history(
    pipeline_env,
    isolated_run_registry,
):
    """连续执行两次，run_id、阶段和历史记录应相互独立。"""
    request = pipeline_env["request"]

    first_result = pipeline.run_pipeline(request)
    second_result = pipeline.run_pipeline(request)

    records = _load_all(isolated_run_registry)
    assert len(records) == 2

    run_ids = {record["run_id"] for record in records}
    assert len(run_ids) == 2

    by_id = {record["run_id"]: record for record in records}
    assert all(record["finished_at"] is not None for record in records)
    assert all(record["duration_seconds"] >= 0 for record in records)

    # 每条记录都应保留本次请求的摘要，而不是被后一次运行覆盖。
    assert all(record["request"]["stock_count"] == 2 for record in records)
    assert all(
        set(record["request"]["symbols"]) == {"600000", "000001"}
        for record in records
    )

    # 两次运行的阶段列表必须是各自的独立记录。
    assert all(record["stages"] for record in records)
    stage_id_sets = [
        {stage["stage_id"] for stage in record["stages"]}
        for record in records
    ]
    assert stage_id_sets[0].isdisjoint(stage_id_sets[1])

    history = run_registry.list_runs(run_dir=isolated_run_registry)
    assert history["total"] == 2
    assert {item["run_id"] for item in history["runs"]} == run_ids

    result_by_status = {
        first_result["status"],
        second_result["status"],
    }
    assert all(record["status"] in result_by_status for record in records)


def test_create_run_failure_does_not_block_pipeline(
    pipeline_env,
    isolated_run_registry,
    monkeypatch,
):
    """Registry 无法创建记录时，核心 Pipeline 仍应完成。"""

    def fail_create(*args, **kwargs):
        raise OSError("injected create_run failure")

    monkeypatch.setattr(pipeline.run_record_registry,
                        "create_run", fail_create)

    result = pipeline.run_pipeline(pipeline_env["request"])

    assert result["status"] in {"PASS", "WARNING", "reused"}
    assert _records(isolated_run_registry) == []


def test_stage_update_failure_does_not_block_pipeline(
    pipeline_env,
    isolated_run_registry,
    monkeypatch,
):
    """阶段持久化失败应降级为观测缺失，不得中断数据处理。"""

    def fail_update(*args, **kwargs):
        raise OSError("injected update_run failure")

    monkeypatch.setattr(pipeline.run_record_registry,
                        "update_run", fail_update)

    result = pipeline.run_pipeline(pipeline_env["request"])

    assert result["status"] in {"PASS", "WARNING", "reused"}

    records = _load_all(isolated_run_registry)
    assert len(records) == 1
    assert records[0]["status"] == result["status"]
    assert records[0]["finished_at"] is not None
    # update_run 被注入为持续失败，因此阶段列表无法写入；最终状态仍应成功落盘。
    assert records[0]["stages"] == []


def test_complete_run_transient_failure_is_retried(
    pipeline_env,
    isolated_run_registry,
    monkeypatch,
):
    """finish() 的首次完成记录失败后，外层包装器应再次尝试完成记录。"""
    real_complete_run = pipeline.run_record_registry.complete_run
    calls = []

    def fail_once_then_complete(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("injected transient complete_run failure")
        return real_complete_run(*args, **kwargs)

    monkeypatch.setattr(
        pipeline.run_record_registry,
        "complete_run",
        fail_once_then_complete,
    )

    result = pipeline.run_pipeline(pipeline_env["request"])

    assert result["status"] in {"PASS", "WARNING", "reused"}
    assert len(calls) == 2

    records = _load_all(isolated_run_registry)
    assert len(records) == 1
    assert records[0]["status"] == result["status"]
    assert records[0]["finished_at"] is not None


def test_early_return_is_persisted_as_final_status(
    pipeline_env,
    isolated_run_registry,
    monkeypatch,
):
    """无采集授权且存在缺失数据时，提前返回也必须完成运行记录。"""
    real_inspect_parquet = pipeline.inspect_parquet

    def report_collection_required(request):
        coverage = real_inspect_parquet(request)
        coverage["repair_tasks"] = [
            {
                "symbol": "600000",
                "intervals": [
                    {
                        "start_date": request.start_date.isoformat(),
                        "end_date": request.end_date.isoformat(),
                    }
                ],
            }
        ]
        return coverage

    monkeypatch.setattr(pipeline, "inspect_parquet",
                        report_collection_required)

    result = pipeline.run_pipeline(
        pipeline_env["request"],
        allow_collect=False,
    )

    assert result["status"] == "COLLECTION_REQUIRED"

    records = _load_all(isolated_run_registry)
    assert len(records) == 1
    assert records[0]["status"] == "COLLECTION_REQUIRED"
    assert records[0]["result"]["status"] == "COLLECTION_REQUIRED"
    assert records[0]["finished_at"] is not None


def test_context_is_reset_after_failure_before_next_run(
    pipeline_env,
    isolated_run_registry,
    monkeypatch,
):
    """一次异常运行后，ContextVar 不得污染下一次正常运行。"""
    real_inspect_parquet = pipeline.inspect_parquet

    def fail_once(_request):
        raise RuntimeError("injected first-run failure")

    monkeypatch.setattr(pipeline, "inspect_parquet", fail_once)

    with pytest.raises(RuntimeError, match="injected first-run failure"):
        pipeline.run_pipeline(pipeline_env["request"])

    assert pipeline._RUN_CONTEXT.get() is None

    # 恢复真实覆盖审计逻辑，再执行第二次运行。
    monkeypatch.setattr(pipeline, "inspect_parquet", real_inspect_parquet)
    second_result = pipeline.run_pipeline(pipeline_env["request"])

    assert second_result["status"] in {"PASS", "WARNING", "reused"}
    assert pipeline._RUN_CONTEXT.get() is None

    records = _load_all(isolated_run_registry)
    assert len(records) == 2

    failed_records = [
        record for record in records if record["status"] == "FAILED"]
    successful_records = [
        record for record in records
        if record["status"] == second_result["status"]
    ]

    assert len(failed_records) == 1
    assert "injected first-run failure" in failed_records[0]["error"]
    assert len(successful_records) == 1

    failed_stage_names = {
        stage["name"]
        for stage in failed_records[0]["stages"]
        if stage["status"] == "FAILED"
    }
    assert "数据覆盖审计" in failed_stage_names

    # 第二次运行不得继承第一次运行的 FAILED 阶段。
    assert all(
        stage["status"] != "FAILED"
        for stage in successful_records[0]["stages"]
    )
