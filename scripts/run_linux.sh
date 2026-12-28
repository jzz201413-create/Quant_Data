#!/usr/bin/env bash
# Foreground server, loopback only by default; usable in SSH and systemd.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="$ROOT/Quant_Data"
PYTHON="$APP/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "Linux environment not found; run scripts/setup_linux.sh first." >&2
  exit 1
fi
cd "$APP"
exec "$PYTHON" run_dashboard.py "$@"
