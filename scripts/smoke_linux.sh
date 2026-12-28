#!/usr/bin/env bash
# Launch an isolated real dashboard and verify the loopback health endpoint.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
PID=""
cleanup() {
  if [[ -n "$PID" ]]; then
    kill "$PID" 2>/dev/null || true
    wait "$PID" 2>/dev/null || true
  fi
  rm -rf -- "$TMP"
}
trap cleanup EXIT
# Independent runtime directory: never modify a user's data/registry.
cp "$ROOT/Quant_Data/config.toml" "$TMP/config.toml"
PYTHON="$ROOT/Quant_Data/.venv/bin/python"
PORT="$("$PYTHON" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
QUANT_DATA_ROOT="$TMP" "$ROOT/scripts/run_linux.sh" --port "$PORT" >"$TMP/dashboard.log" 2>&1 &
PID=$!
if ! "$PYTHON" - "$PORT" "$PID" <<'PY'
import json, os, sys, time, urllib.request
url = f"http://127.0.0.1:{sys.argv[1]}/api/health"
deadline = time.monotonic() + 30
while time.monotonic() < deadline:
    try:
        os.kill(int(sys.argv[2]), 0)
        with urllib.request.urlopen(url, timeout=1) as response:
            assert response.status == 200
            print(json.load(response))
        break
    except OSError:
        time.sleep(.2)
else:
    raise SystemExit("Dashboard did not become healthy")
PY
then
  cat "$TMP/dashboard.log" >&2
  exit 1
fi
echo "Linux dashboard smoke test passed."
