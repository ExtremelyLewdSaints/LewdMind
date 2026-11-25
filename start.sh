#!/usr/bin/env bash
# LewdMind. No args starts the UI on 127.0.0.1:7423.
# If that page already serves the library API from the current Python, exit.
# A process on 7423 that lacks the library API, or that started before the
# current lewdmind/*.py files, is stopped and replaced.
# Any args are passed to the CLI.
set -euo pipefail
cd "$(dirname "$0")"

healthy() {
  LEWDMIND_ROOT="$(pwd)" python3 - <<'PY'
import os
import pathlib
import urllib.request

try:
    body = urllib.request.urlopen("http://127.0.0.1:7423/api/library", timeout=1).read(800)
except Exception:
    raise SystemExit(1)
if b'"folders"' not in body:
    raise SystemExit(1)

root = pathlib.Path(os.environ["LEWDMIND_ROOT"]) / "lewdmind"
newest = max(path.stat().st_mtime for path in root.glob("*.py"))
needle = "python3 -m lewdmind serve --port 7423"
pid = None
for entry in pathlib.Path("/proc").iterdir():
    if not entry.name.isdigit():
        continue
    try:
        cmd = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode(errors="replace")
    except OSError:
        continue
    if needle in cmd and "awk" not in cmd:
        pid = int(entry.name)
        break
if pid is None:
    raise SystemExit(1)
clk = os.sysconf("SC_CLK_TCK")
btime = 0
for line in pathlib.Path("/proc/stat").read_text().splitlines():
    if line.startswith("btime "):
        btime = int(line.split()[1])
        break
stat = pathlib.Path(f"/proc/{pid}/stat").read_text()
fields = stat[stat.rfind(")") + 2 :].split()
started = btime + int(fields[19]) / clk
raise SystemExit(0 if started + 1 >= newest else 1)
PY
}

stop_stale() {
  local pid
  pid="$(ps -eo pid=,cmd= | awk '/python3 -m lewdmind serve --port 7423/ && !/awk/ {print $1; exit}')"
  if [[ -z "${pid}" ]]; then
    return 0
  fi
  kill "${pid}" 2>/dev/null || return 0
  local _
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    if ! ps -p "${pid}" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.1
  done
  kill -9 "${pid}" 2>/dev/null || true
}

if [[ $# -eq 0 ]]; then
  if healthy; then
    exit 0
  fi
  stop_stale
  exec python3 -m lewdmind serve --port 7423
fi
exec python3 -m lewdmind "$@"
