from concurrent.futures import ThreadPoolExecutor

import config
from artifact_registry import ArtifactRegistry


def test_adjustment_aliases_resolve_to_same_storage_layer():
    assert config.get_adjustment_paths("raw") == config.get_adjustment_paths("")
    assert config.get_adjustment_paths("bfq") == config.get_adjustment_paths("raw")
    assert config.get_adjustment_paths("qfq") == config.get_adjustment_paths("qfq")
    assert config.get_adjustment_paths("hfq") == config.get_adjustment_paths("hfq")


def test_lineage_registration_serializes_graph_validation(tmp_path):
    """Concurrent opposite edges cannot both pass DAG validation."""
    from artifact_models import Artifact, ArtifactKey, ArtifactVersion, LineageRecord

    registry = ArtifactRegistry(tmp_path / "registry")
    artifact_a = Artifact.create(ArtifactKey("qlib_dataset", {"dataset": "A"}))
    artifact_b = Artifact.create(ArtifactKey("qlib_dataset", {"dataset": "B"}))
    registry.register_artifact(artifact_a)
    registry.register_artifact(artifact_b)
    version_a = ArtifactVersion.create(artifact_a.artifact_id, "e" * 64, 1, "file:///a")
    version_b = ArtifactVersion.create(artifact_b.artifact_id, "f" * 64, 1, "file:///b")
    registry.register_version(version_a)
    registry.register_version(version_b)
    va_id, vb_id = version_a.version_id, version_b.version_id

    def edge(parent, child, marker):
        return LineageRecord.create(parent, child, marker)

    candidates = [edge(va_id, vb_id, "A_to_B"), edge(vb_id, va_id, "B_to_A")]
    def attempt(item):
        try:
            registry.register_lineage(item)
            return "PASS"
        except Exception:
            return "BLOCKED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, candidates))
    assert outcomes.count("PASS") == 1
    assert len(registry._load_all_lineage()) == 1
