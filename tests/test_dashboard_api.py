from pathlib import Path
import time

from fastapi.testclient import TestClient

from dashboard.app import create_app
from dashboard.jobs import ConversionJobManager
from output_management import OutputManager
from source_management import DataSourceManager


def make_client(tmp_path):
    sources = DataSourceManager(store_path=tmp_path / "sources.json", bootstrap=False)
    outputs = OutputManager(store_path=tmp_path / "outputs.json", output_root=tmp_path / "exports")
    jobs = ConversionJobManager(store_path=tmp_path / "jobs.json")
    app = create_app(source_manager=sources, output_manager=outputs, job_manager=jobs)
    return TestClient(app), sources, outputs


def test_dashboard_health_and_static_ui(tmp_path):
    client, _, _ = make_client(tmp_path)
    response = client.get("/")
    assert response.status_code == 200
    assert "Quant_Data" in response.text
    assert client.get("/api/health").json()["status"] == "ok"


def test_provider_catalog_and_target_catalog_are_exposed(tmp_path):
    client, _, _ = make_client(tmp_path)
    providers = client.get("/api/sources/catalog")
    targets = client.get("/api/outputs/targets")
    assert providers.status_code == 200
    assert any(item["provider"] == "akshare" for item in providers.json()["items"])
    assert {item["target_id"] for item in targets.json()["items"]} >= {"csv", "parquet", "qlib"}


def test_source_crud_and_secret_values_are_not_returned(tmp_path, monkeypatch):
    monkeypatch.setenv("QD_TEST_TOKEN", "super-secret-value")
    client, _, _ = make_client(tmp_path)
    created = client.post("/api/sources", json={
        "source_id": "test-market-source", "name": "Test Market", "category": "market",
        "provider": "akshare", "options": {}, "credential_env": {"token": "QD_TEST_TOKEN"},
        "enabled": True, "is_default": True,
    })
    assert created.status_code == 201, created.text
    assert "super-secret-value" not in created.text
    source_id = created.json()["source_id"]
    assert client.get(f"/api/sources/{source_id}").status_code == 200
    updated = client.patch(f"/api/sources/{source_id}", json={"name": "Renamed Source"})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Renamed Source"
    assert client.get("/api/sources/export").status_code == 200
    assert client.delete(f"/api/sources/{source_id}").status_code == 400  # default source protection
    assert client.post(f"/api/sources/{source_id}/default").status_code == 200


def test_source_create_rejects_unknown_fields(tmp_path):
    client, _, _ = make_client(tmp_path)
    response = client.post("/api/sources", json={
        "name": "Invalid", "category": "market", "provider": "akshare", "api_key": "plaintext"
    })
    assert response.status_code == 422


def test_source_import_endpoint(tmp_path):
    client, _, _ = make_client(tmp_path)
    payload = {"schema_version": 1, "sources": [{
        "source_id": "imported-market", "name": "Imported", "category": "market", "provider": "akshare",
        "enabled": True, "is_default": False, "options": {}, "credential_env": {},
        "runtime": {"timeout_seconds": 30, "max_retries": 3, "retry_backoff_seconds": 1, "rate_limit_per_second": None},
        "tags": [], "description": "", "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"
    }]}
    response = client.post("/api/sources/import", json={"payload": payload})
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 1


def test_conversion_is_submitted_as_background_job(tmp_path):
    client, _, _ = make_client(tmp_path)
    source_dir = tmp_path / "canonical"
    source_dir.mkdir()
    # Conversion worker reaches OutputManager and fails cleanly because there are no Parquet files.
    response = client.post("/api/outputs/conversions", json={
        "target_id": "csv", "source_dir": str(source_dir), "adjustment": "raw"
    })
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    for _ in range(50):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"SUCCESS", "FAILED"}:
            break
        time.sleep(0.02)
    assert job["status"] == "FAILED"
    assert "Parquet" in job["error"]["message"]


def test_unknown_job_returns_404(tmp_path):
    client, _, _ = make_client(tmp_path)
    assert client.get("/api/jobs/not-a-job").status_code == 404


def test_dataset_verify_endpoint_returns_404_for_unknown_dataset(tmp_path):
    client, _, _ = make_client(tmp_path)
    assert client.post("/api/outputs/datasets/missing/verify").status_code == 404


def test_job_store_recovers_unfinished_jobs_as_interrupted(tmp_path):
    from dashboard.jobs import ConversionJobManager
    store = tmp_path / "jobs.json"
    first = ConversionJobManager(store_path=store)
    with first._lock:
        first._jobs["unfinished"] = {
            "job_id": "unfinished", "kind": "OUTPUT_CONVERSION", "status": "RUNNING",
            "created_at": "2026-01-01T00:00:00+00:00", "started_at": "2026-01-01T00:00:01+00:00",
            "finished_at": None, "summary": {}, "result": None, "error": None,
        }
        first._persist()
    first.shutdown(wait=True)
    second = ConversionJobManager(store_path=store)
    record = second.get("unfinished")
    assert record["status"] == "INTERRUPTED"
    assert record["error"]["type"] == "ProcessInterrupted"
    second.shutdown(wait=True)
