#!/usr/bin/env bash
# Run from any directory; installs into Quant_Data/.venv, never globally.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/Quant_Data"
PYTHON="${PYTHON:-python3.12}"
BUILD_RUST=1
case "${1:-}" in
  "") ;;
  --python-only) BUILD_RUST=0 ;;
  -h|--help) echo "Usage: PYTHON=python3.12 $0 [--python-only]"; exit 0 ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac
if ! command -v "$PYTHON" >/dev/null; then
  echo "Python 3.12 is required (set PYTHON to its executable)." >&2; exit 1
fi
"$PYTHON" -c 'import sys; assert sys.version_info[:2] == (3, 12), "Python 3.12 required"'
if [[ -d "$APP/.venv" && ! -x "$APP/.venv/bin/python" ]]; then
  echo "Existing .venv is not a Linux virtual environment; move it aside and retry." >&2; exit 1
fi
if [[ "$BUILD_RUST" == 1 ]] && ! command -v cargo >/dev/null; then
  echo "Rust/Cargo is required. Install the stable toolchain or use --python-only." >&2; exit 1
fi
if [[ ! -x "$APP/.venv/bin/python" ]]; then
  "$PYTHON" -m venv "$APP/.venv"
fi
VENV="$APP/.venv"
"$VENV/bin/python" -c 'import sys; assert sys.version_info[:2] == (3, 12), "Existing .venv must use Python 3.12"'
"$VENV/bin/python" -m pip install -r "$APP/requirements-dev.txt"
if [[ "$BUILD_RUST" == 1 ]]; then
  "$VENV/bin/python" -m pip install 'maturin>=1.17,<2.0'
  export VIRTUAL_ENV="$VENV"
  export PATH="$VENV/bin:$PATH"
  (cd "$ROOT/quant_engine" && maturin develop --locked --release)
  (cd "$APP" && "$VENV/bin/python" -c 'import quant_engine_bridge as b; assert b.RUST_ENGINE_AVAILABLE, "Rust bridge was not loaded"')
else
  echo "Skipped Rust compilation; the NumPy fallback is supported."
fi
"$VENV/bin/python" -m pip check
echo "Ready. Start with: $ROOT/scripts/run_linux.sh"
