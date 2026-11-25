#!/usr/bin/env bash
# LewdMind. No args starts the UI on 127.0.0.1:7423.
# Any args are passed to the CLI. This script does not inspect or stop
# another process, so it stays the same on macOS and other Unix systems.
set -euo pipefail
cd "$(dirname "$0")"

if [[ $# -eq 0 ]]; then
  exec python3 -m lewdmind serve --port 7423
fi
exec python3 -m lewdmind "$@"
