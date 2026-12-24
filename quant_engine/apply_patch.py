from pathlib import Path
import shutil
import sys

if len(sys.argv) != 2:
    raise SystemExit("Usage: python apply_patch.py <Quant_Data_project_root>")

target = Path(sys.argv[1]).resolve()
if not target.is_dir():
    raise SystemExit(f"Quant_Data directory not found: {target}")

source = Path(__file__).resolve().parent / "Quant_Data"
for name in ("quant_engine_bridge.py", "validator.py", "cleaner.py", "qlib_converter.py"):
    src = source / name
    dst = target / name
    if not src.is_file():
        raise SystemExit(f"Patch file missing: {src}")
    if dst.exists():
        backup = dst.with_suffix(dst.suffix + ".pre_rust_backup")
        shutil.copy2(dst, backup)
        print(f"Backup: {backup}")
    shutil.copy2(src, dst)
    print(f"Installed: {dst}")
