from __future__ import annotations

import hashlib

import pytest

from artifact_models import (
    Artifact,
    ArtifactKey,
    ArtifactModelError,
    ArtifactVersion,
    LineageRecord,
    RunAssociation,
    calculate_file_sha256,
    generate_artifact_id,
    generate_version_id,
)


def test_artifact_id_is_stable_and_independent_of_mapping_order():
    first = ArtifactKey.stock_daily("000001", "qfq")
    second = ArtifactKey(
        artifact_type="stock_daily",
        identity={
            "frequency": "daily",
            "adjustment": "QFQ",
            "symbol": "000001",
            "market": "cn_a_share",
        },
    )
    assert generate_artifact_id(first) == generate_artifact_id(second)


def test_adjustment_layers_have_distinct_artifact_ids():
    raw = ArtifactKey.stock_daily("000001", "raw")
    qfq = ArtifactKey.stock_daily("000001", "qfq")
    hfq = ArtifactKey.stock_daily("000001", "hfq")
    assert len({
        generate_artifact_id(raw),
        generate_artifact_id(qfq),
        generate_artifact_id(hfq),
    }) == 3


def test_bfq_alias_normalizes_to_raw():
    raw = ArtifactKey.stock_daily("000001", "raw")
    bfq = ArtifactKey.stock_daily("000001", "bfq")
    assert raw == bfq
    assert generate_artifact_id(raw) == generate_artifact_id(bfq)


def test_artifact_round_trip():
    artifact = Artifact.create(ArtifactKey.stock_daily("600000", "qfq"))
    restored = Artifact.from_dict(artifact.to_dict())
    assert restored == artifact


def test_version_id_is_content_addressed_per_artifact():
    artifact_id = "a" * 64
    file_hash = "b" * 64
    first = generate_version_id(artifact_id, file_hash)
    second = generate_version_id(artifact_id, file_hash)
    assert first == second
    assert first != generate_version_id("c" * 64, file_hash)
    assert first != generate_version_id(artifact_id, "d" * 64)


def test_artifact_version_round_trip_and_validation():
    artifact_id = "a" * 64
    file_hash = "b" * 64
    version = ArtifactVersion.create(
        artifact_id=artifact_id,
        file_sha256=file_hash,
        file_size_bytes=128,
        storage_uri="Data/QFQ/Stock_Daily/000001.parquet",
        row_count=10,
        min_trade_date="2026-01-01",
        max_trade_date="2026-01-14",
        run_id="run_123",
        provider="akshare",
        source_api="stock_zh_a_hist_tx",
        processing_parameters={"adjustment": "qfq"},
    )
    assert ArtifactVersion.from_dict(version.to_dict()) == version

    with pytest.raises(ArtifactModelError):
        ArtifactVersion.create(
            artifact_id=artifact_id,
            file_sha256=file_hash,
            file_size_bytes=128,
            storage_uri="x.parquet",
            min_trade_date="2026-02-01",
            max_trade_date="2026-01-01",
        )


def test_lineage_record_round_trip_and_self_edge_rejected():
    parent = "1" * 64
    child = "2" * 64
    record = LineageRecord.create(
        parent_version_id=parent,
        child_version_id=child,
        transformation="cleaning",
        parameters={"remove_invalid_rows": True},
        run_id="run_123",
    )
    assert LineageRecord.from_dict(record.to_dict()) == record

    with pytest.raises(ArtifactModelError):
        LineageRecord.create(parent, parent, "cleaning")


def test_run_association_round_trip():
    association = RunAssociation(
        run_id="run_123",
        artifact_id="a" * 64,
        version_id="b" * 64,
        role="produced",
    )
    assert RunAssociation.from_dict(association.to_dict()) == association


def test_file_sha256_reads_file_in_chunks(tmp_path):
    path = tmp_path / "sample.bin"
    payload = b"Quant_Data" * 1000
    path.write_bytes(payload)
    assert calculate_file_sha256(path, chunk_size=37) == hashlib.sha256(payload).hexdigest()


def test_invalid_stock_identity_is_rejected():
    with pytest.raises(ArtifactModelError):
        ArtifactKey.stock_daily("1", "qfq")

    with pytest.raises(ArtifactModelError):
        ArtifactKey.stock_daily("000001", "split-adjusted")


def test_version_identity_rejects_malformed_hashes():
    with pytest.raises(ArtifactModelError):
        generate_version_id("not-a-hash", "b" * 64)
