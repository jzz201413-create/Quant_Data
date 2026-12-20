from __future__ import annotations

import hashlib
import json

import pytest

from artifact_models import (
    Artifact,
    ArtifactKey,
    ArtifactVersion,
    LineageRecord,
    RunAssociation,
)
from artifact_registry import (
    ArtifactAlreadyExistsError,
    ArtifactNotFoundError,
    ArtifactRecordCorruptError,
    ArtifactRegistry,
    LineageValidationError,
    RunAssociationError,
    VersionAlreadyExistsError,
    VersionNotFoundError,
)


def make_artifact(
    symbol: str = "000001",
    created_at: str = "2026-12-20T00:00:00+00:00",
):
    key = ArtifactKey.stock_daily(
        symbol=symbol, adjustment="raw", frequency="1d", market="CN_A_SHARE"
    )
    return Artifact.create(key, created_at=created_at)


def make_version(
    artifact_id: str,
    content: bytes = b"sample parquet content",
    storage_uri: str = "Data/Raw/Stock_Daily/000001.parquet",
    **metadata,
):
    digest = hashlib.sha256(content).hexdigest()
    return ArtifactVersion.create(
        artifact_id=artifact_id,
        file_sha256=digest,
        file_size_bytes=len(content),
        storage_uri=storage_uri,
        **metadata,
    )


def register_artifact_and_version(registry, symbol="000001", content=b"sample"):
    artifact = make_artifact(symbol)
    registry.register_artifact(artifact)
    version = make_version(artifact.artifact_id, content=content)
    registry.register_version(version)
    return artifact, version


def register_version_chain(registry):
    artifact, v1 = register_artifact_and_version(
        registry, "000001", b"version-1"
    )
    v2 = make_version(artifact.artifact_id, content=b"version-2")
    v3 = make_version(artifact.artifact_id, content=b"version-3")
    registry.register_version(v2)
    registry.register_version(v3)
    return artifact, v1, v2, v3


# Artifact persistence

def test_registry_initializes_directory_layout(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    assert registry.artifacts_dir.is_dir()
    assert registry.versions_dir.is_dir()
    assert registry.lineage_dir.is_dir()
    assert registry.runs_dir.is_dir()


def test_register_and_get_artifact_round_trip(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    assert registry.register_artifact(artifact) == artifact
    assert registry.get_artifact(artifact.artifact_id) == artifact


def test_register_identical_artifact_is_idempotent(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    registry.register_artifact(artifact)
    registry.register_artifact(artifact)
    assert len(list(registry.artifacts_dir.glob("*.json"))) == 1


def test_existing_artifact_is_never_overwritten(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    first = make_artifact(created_at="2026-12-20T00:00:00+00:00")
    conflicting = make_artifact(created_at="2026-12-20T01:00:00+00:00")
    registry.register_artifact(first)
    with pytest.raises(ArtifactAlreadyExistsError):
        registry.register_artifact(conflicting)
    assert registry.get_artifact(first.artifact_id) == first


def test_get_missing_artifact_raises(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    with pytest.raises(ArtifactNotFoundError):
        registry.get_artifact("a" * 64)


def test_corrupt_artifact_json_raises(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    (registry.artifacts_dir / f"{artifact.artifact_id}.json").write_text(
        "{broken json", encoding="utf-8"
    )
    with pytest.raises(ArtifactRecordCorruptError):
        registry.get_artifact(artifact.artifact_id)


def test_artifact_filename_id_mismatch_is_rejected(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    wrong_id = "b" * 64
    (registry.artifacts_dir / f"{wrong_id}.json").write_text(
        json.dumps(artifact.to_dict()), encoding="utf-8"
    )
    with pytest.raises(ArtifactRecordCorruptError):
        registry.get_artifact(wrong_id)


# Version persistence

def test_register_and_get_version_round_trip(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    registry.register_artifact(artifact)
    version = make_version(artifact.artifact_id, row_count=100)
    assert registry.register_version(version) == version
    assert registry.get_version(version.version_id) == version


def test_register_identical_version_is_idempotent(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact, version = register_artifact_and_version(registry)
    registry.register_version(version)
    assert len(list(registry.versions_dir.glob("*.json"))) == 1


def test_same_artifact_and_same_hash_map_to_same_version_id(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    registry.register_artifact(artifact)
    first = make_version(
        artifact.artifact_id, content=b"identical bytes",
        created_at="2026-12-20T00:00:00+00:00"
    )
    second = make_version(
        artifact.artifact_id, content=b"identical bytes",
        created_at="2026-12-20T00:00:00+00:00"
    )
    assert first.version_id == second.version_id
    registry.register_version(first)
    registry.register_version(second)
    assert len(registry.list_versions(artifact.artifact_id)) == 1


def test_different_file_hash_creates_different_version(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    registry.register_artifact(artifact)
    first = make_version(artifact.artifact_id, content=b"version one")
    second = make_version(artifact.artifact_id, content=b"version two")
    registry.register_version(first)
    registry.register_version(second)
    assert first.version_id != second.version_id
    assert len(registry.list_versions(artifact.artifact_id)) == 2


def test_version_cannot_be_registered_without_artifact(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    version = make_version("c" * 64)
    with pytest.raises(ArtifactNotFoundError):
        registry.register_version(version)


def test_get_missing_version_raises(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    with pytest.raises(VersionNotFoundError):
        registry.get_version("d" * 64)


def test_version_record_is_not_overwritten(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    registry.register_artifact(artifact)
    original = make_version(
        artifact.artifact_id, content=b"fixed bytes",
        created_at="2026-12-20T00:00:00+00:00"
    )
    conflicting = make_version(
        artifact.artifact_id, content=b"fixed bytes",
        created_at="2026-12-20T01:00:00+00:00"
    )
    registry.register_version(original)
    with pytest.raises(VersionAlreadyExistsError):
        registry.register_version(conflicting)
    assert registry.get_version(original.version_id) == original


def test_list_versions_is_scoped_to_artifact(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact_a = make_artifact("000001")
    artifact_b = make_artifact("000002")
    registry.register_artifact(artifact_a)
    registry.register_artifact(artifact_b)
    version_a = make_version(artifact_a.artifact_id, content=b"A")
    version_b = make_version(artifact_b.artifact_id, content=b"B")
    registry.register_version(version_a)
    registry.register_version(version_b)
    assert [v.version_id for v in registry.list_versions(artifact_a.artifact_id)] == [
        version_a.version_id
    ]


def test_corrupt_version_json_raises(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    registry.register_artifact(artifact)
    version = make_version(artifact.artifact_id)
    (registry.versions_dir / f"{version.version_id}.json").write_text(
        "{broken json", encoding="utf-8"
    )
    with pytest.raises(ArtifactRecordCorruptError):
        registry.get_version(version.version_id)


# RunAssociation persistence

def test_register_and_list_run_associations_round_trip(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact, version = register_artifact_and_version(registry)
    association = RunAssociation(
        run_id="run-001", artifact_id=artifact.artifact_id,
        version_id=version.version_id, role="produced"
    )
    assert registry.register_run_association(association) == association
    assert registry.list_run_associations("run-001") == [association]


def test_one_version_can_be_associated_with_multiple_runs(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact, version = register_artifact_and_version(registry)
    first = RunAssociation(
        run_id="run-001", artifact_id=artifact.artifact_id,
        version_id=version.version_id, role="produced"
    )
    second = RunAssociation(
        run_id="run-002", artifact_id=artifact.artifact_id,
        version_id=version.version_id, role="reused"
    )
    registry.register_run_association(first)
    registry.register_run_association(second)
    assert registry.list_run_associations("run-001") == [first]
    assert registry.list_run_associations("run-002") == [second]


def test_one_run_can_be_associated_with_multiple_versions(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact_a, version_a = register_artifact_and_version(
        registry, "000001", b"data-A"
    )
    artifact_b, version_b = register_artifact_and_version(
        registry, "000002", b"data-B"
    )
    association_a = RunAssociation(
        run_id="run-shared", artifact_id=artifact_a.artifact_id,
        version_id=version_a.version_id, role="produced"
    )
    association_b = RunAssociation(
        run_id="run-shared", artifact_id=artifact_b.artifact_id,
        version_id=version_b.version_id, role="produced"
    )
    registry.register_run_association(association_a)
    registry.register_run_association(association_b)
    assert registry.list_run_associations("run-shared") == [
        association_a, association_b
    ]


def test_duplicate_run_association_is_idempotent(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact, version = register_artifact_and_version(registry)
    association = RunAssociation(
        run_id="run-001", artifact_id=artifact.artifact_id,
        version_id=version.version_id
    )
    registry.register_run_association(association)
    registry.register_run_association(association)
    assert registry.list_run_associations("run-001") == [association]


def test_conflicting_run_association_is_rejected(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact, version = register_artifact_and_version(registry)
    first = RunAssociation(
        run_id="run-001", artifact_id=artifact.artifact_id,
        version_id=version.version_id, role="produced",
        created_at="2026-12-20T00:00:00+00:00"
    )
    conflicting = RunAssociation(
        run_id="run-001", artifact_id=artifact.artifact_id,
        version_id=version.version_id, role="reused",
        created_at="2026-12-20T00:00:00+00:00"
    )
    registry.register_run_association(first)
    with pytest.raises(RunAssociationError):
        registry.register_run_association(conflicting)


def test_association_requires_registered_version(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact = make_artifact()
    registry.register_artifact(artifact)
    association = RunAssociation(
        run_id="run-001", artifact_id=artifact.artifact_id,
        version_id="e" * 64
    )
    with pytest.raises(VersionNotFoundError):
        registry.register_run_association(association)


def test_association_artifact_must_match_version_artifact(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact_a, version_a = register_artifact_and_version(
        registry, "000001", b"data-A"
    )
    artifact_b = make_artifact("000002")
    registry.register_artifact(artifact_b)
    association = RunAssociation(
        run_id="run-001", artifact_id=artifact_b.artifact_id,
        version_id=version_a.version_id
    )
    with pytest.raises(RunAssociationError):
        registry.register_run_association(association)


def test_unknown_run_returns_empty_list(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    assert registry.list_run_associations("run-not-found") == []


def test_run_id_is_not_used_as_raw_filesystem_path(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact, version = register_artifact_and_version(registry)
    association = RunAssociation(
        run_id="../../outside/path", artifact_id=artifact.artifact_id,
        version_id=version.version_id
    )
    registry.register_run_association(association)
    assert registry.list_run_associations("../../outside/path") == [association]


# Lineage persistence

def test_register_and_list_lineage_round_trip(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, parent, child, _ = register_version_chain(registry)
    lineage = LineageRecord.create(
        parent_version_id=parent.version_id,
        child_version_id=child.version_id,
        transformation="clean_and_normalize",
        parameters={"cleaner_version": "1.2"},
        run_id="run-lineage-001",
    )

    assert registry.register_lineage(lineage) == lineage
    assert registry.list_lineage(parent.version_id) == [lineage]
    assert registry.list_lineage(child.version_id) == [lineage]


def test_duplicate_lineage_registration_is_idempotent(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, parent, child, _ = register_version_chain(registry)
    lineage = LineageRecord.create(
        parent.version_id, child.version_id, "transform"
    )
    registry.register_lineage(lineage)
    registry.register_lineage(lineage)
    assert len(list(registry.lineage_dir.glob("*.json"))) == 1


def test_lineage_requires_both_versions_to_exist(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, parent, _, _ = register_version_chain(registry)
    invalid = LineageRecord.create(
        parent.version_id, "f" * 64, "transform"
    )
    with pytest.raises(VersionNotFoundError):
        registry.register_lineage(invalid)


def test_lineage_cycle_is_rejected(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, v1, v2, v3 = register_version_chain(registry)
    edge_1 = LineageRecord.create(v1.version_id, v2.version_id, "step-1")
    edge_2 = LineageRecord.create(v2.version_id, v3.version_id, "step-2")
    registry.register_lineage(edge_1)
    registry.register_lineage(edge_2)

    cycle = LineageRecord.create(v3.version_id, v1.version_id, "cycle")
    with pytest.raises(LineageValidationError, match="有向环"):
        registry.register_lineage(cycle)


def test_lineage_can_form_a_branching_dag_without_cycle(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, v1, v2, v3 = register_version_chain(registry)
    first = LineageRecord.create(v1.version_id, v2.version_id, "branch-a")
    second = LineageRecord.create(v1.version_id, v3.version_id, "branch-b")
    registry.register_lineage(first)
    registry.register_lineage(second)

    assert registry.list_lineage(v1.version_id) == [first, second]


def test_list_lineage_returns_incoming_and_outgoing_edges(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, v1, v2, v3 = register_version_chain(registry)
    incoming = LineageRecord.create(v1.version_id, v2.version_id, "in")
    outgoing = LineageRecord.create(v2.version_id, v3.version_id, "out")
    registry.register_lineage(incoming)
    registry.register_lineage(outgoing)

    assert registry.list_lineage(v2.version_id) == [incoming, outgoing]


def test_lineage_record_is_not_overwritten(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, parent, child, _ = register_version_chain(registry)
    first = LineageRecord.create(
        parent.version_id, child.version_id, "transform",
        parameters={"revision": 1}
    )
    conflicting = LineageRecord.create(
        parent.version_id, child.version_id, "transform",
        parameters={"revision": 2}
    )
    registry.register_lineage(first)
    # Different parameters produce a different lineage ID; both are distinct
    # transformation records and are therefore valid separate edges.
    registry.register_lineage(conflicting)
    assert len(registry.list_lineage(parent.version_id)) == 2


def test_corrupt_lineage_json_raises(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, parent, child, _ = register_version_chain(registry)
    lineage = LineageRecord.create(parent.version_id, child.version_id, "transform")
    path = registry.lineage_dir / f"{lineage.lineage_id}.json"
    path.write_text("{broken json", encoding="utf-8")

    with pytest.raises(ArtifactRecordCorruptError):
        registry.list_lineage(parent.version_id)


def test_lineage_filename_id_mismatch_is_rejected(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    _, parent, child, _ = register_version_chain(registry)
    lineage = LineageRecord.create(parent.version_id, child.version_id, "transform")
    wrong_path = registry.lineage_dir / f"{'a' * 64}.json"
    wrong_path.write_text(json.dumps(lineage.to_dict()), encoding="utf-8")

    with pytest.raises(ArtifactRecordCorruptError):
        registry.list_lineage(parent.version_id)


def test_no_temporary_files_remain_after_all_registrations(tmp_path):
    registry = ArtifactRegistry(tmp_path / "registry")
    artifact, v1, v2, _ = register_version_chain(registry)
    association = RunAssociation(
        run_id="run-001", artifact_id=artifact.artifact_id,
        version_id=v1.version_id
    )
    lineage = LineageRecord.create(v1.version_id, v2.version_id, "transform")
    registry.register_run_association(association)
    registry.register_lineage(lineage)

    assert list(registry.artifacts_dir.glob(".*.tmp")) == []
    assert list(registry.versions_dir.glob(".*.tmp")) == []
    assert list(registry.lineage_dir.glob(".*.tmp")) == []
    assert not list(registry.runs_dir.rglob(".*.tmp"))
