#!/usr/bin/env bash
# Run the watcher every 20 minutes with cron (Linux, Raspberry Pi, a small VPS).
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PY="$DIR/.venv/bin/python"; [[ -x "$PY" ]] || PY="$(command -v python3)"
LINE="*/20 * * * * cd $DIR && $PY -m towerwatch check >> $DIR/data/watch.log 2>&1"
( crontab -l 2>/dev/null | grep -v "towerwatch check" ; echo "$LINE" ) | crontab -
echo "Installed cron entry:"; echo "  $LINE"
