"""Start the Quant_Data local web dashboard."""
from __future__ import annotations

import argparse

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Quant_Data Dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: localhost only)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        print("WARNING: Dashboard API has no built-in user authentication. Exposing it beyond localhost is not recommended.")
    uvicorn.run("dashboard.app:app", host=args.host, port=args.port, reload=False, access_log=True)


if __name__ == "__main__":
    main()
