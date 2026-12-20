from __future__ import annotations

import json
from pathlib import Path

import config
import run_registry
from artifact_registry import ArtifactRegistry
from artifact_registrar import ArtifactRegistrar

# 必须与 pipeline._register_qlib_lineage() 使用完全相同的项目根目录推导。
QLIB_DATA_DIR = Path(config.QLIB_DATA_DIR).expanduser().resolve()
if QLIB_DATA_DIR.parent.name.lower() == "data":
    ROOT = QLIB_DATA_DIR.parent.parent
else:
    ROOT = Path(config.PROJECT_ROOT).expanduser().resolve()

# Pipeline 的 ArtifactRegistrar(project_root=ROOT) 默认使用此目录。
ARTIFACT_ROOT = ROOT / "Artifact_Registry"

# Run Registry 的 create_run() 未传 run_dir，因此使用其自身默认目录。
RUN_ROOT = Path(run_registry.get_default_run_dir()).expanduser().resolve()


def fail(message: str) -> None:
    raise RuntimeError(message)


def load_candidate_runs(registry: ArtifactRegistry):
    candidates = []
    if not RUN_ROOT.is_dir():
        fail(f"Run Registry 目录不存在：{RUN_ROOT}")

    run_files = sorted(RUN_ROOT.glob("*.json"))
    print(f"Run Registry records: {len(run_files)} | {RUN_ROOT}")
    total_associations = 0
    qlib_associations = 0

    for path in run_files:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            run_id = record.get("run_id", path.stem)
            associations = registry.list_run_associations(run_id)
            total_associations += len(associations)
            qlib = []
            for association in associations:
                artifact = registry.get_artifact(association.artifact_id)
                artifact_type = str(artifact.key.artifact_type).lower()
                if artifact_type == "qlib_dataset":
                    qlib.append((association, artifact))
            qlib_associations += len(qlib)
            if qlib:
                candidates.append((record.get("started_at", ""), run_id, record, qlib, associations))
        except Exception as exc:
            print(f"[WARN] 跳过无法读取的运行记录 {path.name}: {exc}")

    print(
        f"Registry associations: {total_associations} total | "
        f"{qlib_associations} Qlib associations | "
        f"{len(candidates)} candidate runs"
    )
    return sorted(candidates, key=lambda item: item[0], reverse=True)


def audit_run(item, registry: ArtifactRegistry) -> bool:
    _, run_id, run_record, qlib_entries, associations = item
    print("\n" + "=" * 72)
    print(f"Run: {run_id} | status={run_record.get('status')}")

    qlib_outputs = [entry for entry in qlib_entries if entry[0].role in {"produced", "reused"}]
    if len(qlib_outputs) != 1:
        print(f"[FAIL] 当前 Run 应有且仅有一个 Qlib 输出关联，实际：{len(qlib_outputs)}")
        return False

    output_assoc, artifact = qlib_outputs[0]
    version = registry.get_version(output_assoc.version_id)
    print(f"[PASS] Qlib Artifact: {artifact.artifact_id}")
    print(f"[PASS] Qlib Version:  {version.version_id}")
    print(f"[INFO] output role:   {output_assoc.role}")
    print(f"[INFO] content SHA256:{version.file_sha256}")
    print(f"[INFO] storage URI:   {version.storage_uri}")

    provider_dir = (ROOT / Path(version.storage_uri)).resolve()
    if not provider_dir.is_dir():
        print(f"[FAIL] Qlib 数据目录不存在：{provider_dir}")
        return False

    try:
        actual_hash, total_size, file_count = ArtifactRegistrar._hash_directory(provider_dir)
    except Exception as exc:
        print(f"[FAIL] 无法重新计算 Qlib 目录哈希：{exc}")
        return False

    hash_ok = actual_hash == version.file_sha256 and total_size == version.file_size_bytes
    print(f"[{'PASS' if hash_ok else 'FAIL'}] Qlib 内容哈希/字节数复核 | files={file_count} | bytes={total_size}")
    if not hash_ok:
        return False

    manifest_path = provider_dir / ".qlib_converter_manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_sources = int(manifest["source_files"])
        audited_sources = manifest["source_audit"]
    except Exception as exc:
        print(f"[FAIL] 无法读取 converter manifest/source_audit：{exc}")
        return False

    lineage = [
        edge for edge in registry.list_lineage(version.version_id)
        if edge.child_version_id == version.version_id and edge.run_id == run_id
    ]
    parent_ids = {edge.parent_version_id for edge in lineage}
    expected_parent_ids = set()
    for edge in lineage:
        expected_parent_ids.add(edge.parent_version_id)

    parent_associations = {
        assoc.version_id: assoc
        for assoc in associations
        if assoc.version_id in parent_ids
    }
    parent_types_ok = True
    for parent_id in parent_ids:
        parent_version = registry.get_version(parent_id)
        parent_artifact = registry.get_artifact(parent_version.artifact_id)
        if parent_artifact.key.artifact_type != "stock_daily":
            parent_types_ok = False

    lineage_ok = (
        len(audited_sources) == expected_sources
        and len(lineage) == expected_sources
        and len(parent_ids) == expected_sources
        and len(parent_associations) == expected_sources
        and parent_types_ok
    )
    print(
        f"[{'PASS' if lineage_ok else 'FAIL'}] Raw → Qlib lineage | "
        f"manifest_sources={expected_sources} | edges={len(lineage)} | "
        f"unique_parents={len(parent_ids)} | run_associations={len(parent_associations)}"
    )
    if not lineage_ok:
        print("       检查：source_audit、Lineage parent、当前 Run 的源版本关联数量及类型。")
        return False

    bad_edges = [edge for edge in lineage if edge.transformation != "validate_clean_convert_to_qlib"]
    if bad_edges:
        print(f"[FAIL] 存在非预期 transformation：{[edge.transformation for edge in bad_edges]}")
        return False
    print("[PASS] 所有 Lineage transformation 均为 validate_clean_convert_to_qlib")
    print("[PASS] Qlib 输出关联与所有源版本关联均属于当前 Run")
    return True


def main() -> int:
    if not ARTIFACT_ROOT.is_dir():
        fail(f"Artifact Registry 目录不存在：{ARTIFACT_ROOT}")

    registry = ArtifactRegistry(ARTIFACT_ROOT)
    candidates = load_candidate_runs(registry)
    if not candidates:
        print("没有找到带 Qlib Dataset Artifact Association 的 Pipeline Run。")
        print("请先使用当前版本 pipeline.py 正常运行一次 Pipeline。")
        return 2

    print(f"Project root:       {ROOT}")
    print(f"Configured root:    {Path(config.PROJECT_ROOT).resolve()}")
    print(f"Qlib data directory:{QLIB_DATA_DIR}")
    print(f"Artifact Registry:  {ARTIFACT_ROOT}")
    print(f"Run Registry:       {RUN_ROOT}")
    print(f"找到 {len(candidates)} 个包含 Qlib Artifact 的 Run，审计最近两个。")
    selected = candidates[:2]
    results = [audit_run(item, registry) for item in selected]

    if len(selected) == 2:
        first = selected[0][3]
        second = selected[1][3]
        latest_output = next((a for a, art in first if art.key.artifact_type == "qlib_dataset" and a.role in {"produced", "reused"}), None)
        previous_output = next((a for a, art in second if art.key.artifact_type == "qlib_dataset" and a.role in {"produced", "reused"}), None)
        if latest_output and previous_output:
            same_version = latest_output.version_id == previous_output.version_id
            roles = {latest_output.role, previous_output.role}
            print("\n" + "=" * 72)
            print(f"Cache comparison: same_version={same_version}, roles={sorted(roles)}")
            if same_version and roles == {"produced", "reused"}:
                print("[PASS] 两次运行复用同一 Qlib Version，且 produced/reused 角色区分正确。")
            else:
                print("[INFO] 最近两次 Qlib Run 未形成 produced → reused 配对。")
                print("       若要验收缓存复用，请在相同请求参数下再运行一次 Pipeline，再执行本脚本。")

    if all(results):
        print("\nD08.4 lineage audit: PASS")
        return 0
    print("\nD08.4 lineage audit: FAIL")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
