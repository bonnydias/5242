#!/usr/bin/env bash
# One-command setup for Mac (and Linux): install, phone alerts, first check, check every 20 minutes.
#   cd ~/tower5242-watch && bash scripts/setup_mac.sh
# Options: --no-schedule  (set everything up but don't install the 20-minute schedule)
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"
SCHEDULE=1
[[ "${1:-}" == "--no-schedule" ]] && SCHEDULE=0

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

case "$DIR" in
  "$HOME/Documents"*|"$HOME/Desktop"*|"$HOME/Downloads"*|"$HOME/Library/Mobile Documents"*)
    if [[ "$(uname)" == "Darwin" ]]; then
      echo "This folder is inside Documents, Desktop, Downloads or iCloud. macOS stops background jobs"
      echo "from reading those, so the 20-minute checks would silently fail. Move it first:"
      echo "  mv \"$DIR\" ~/tower5242-watch && cd ~/tower5242-watch && bash scripts/setup_mac.sh"
      exit 1
    fi ;;
esac

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Get it from https://www.python.org/downloads/ and run this again."; exit 1
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Python 3.10 or newer is needed (you have $(python3 --version)). Install it from https://www.python.org/downloads/"; exit 1
fi

say "1/5  Installing (a few minutes the first time)"
[[ -d .venv ]] || python3 -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt
if [[ -n "${CHROMIUM_PATH:-}" ]]; then
  echo "Using the Chromium at CHROMIUM_PATH=$CHROMIUM_PATH"
else
  .venv/bin/python -m playwright install chromium
fi

say "2/5  Phone alerts"
[[ -f .env ]] || cp .env.example .env
if ! grep -qE '^NTFY_TOPIC=.+' .env; then
  TOPIC="5242-watch-$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
  sed -i.bak "s/^NTFY_TOPIC=.*/NTFY_TOPIC=$TOPIC/" .env && rm -f .env.bak
fi
TOPIC="$(grep -E '^NTFY_TOPIC=' .env | head -1 | cut -d= -f2)"
if [[ ! -f config.yaml ]]; then
  printf 'alerts:\n  channels:\n    ntfy: {enabled: true}\n' > config.yaml
fi
echo "On your phone: install the free \"ntfy\" app, tap +, and subscribe to this topic:"
echo
echo "    $TOPIC"
echo
echo "(Keep it private: anyone who knows the topic name can read your alerts.)"
if [[ -t 0 ]]; then read -r -p "Press Enter once you have subscribed... " _; fi

say "3/5  Sending a test alert"
.venv/bin/python -m towerwatch test-alert || echo "The test alert did not reach ntfy. Check the topic in the app and in .env."

say "4/5  First price check (takes a few minutes)"
.venv/bin/python -m towerwatch check || true

if [[ $SCHEDULE == 1 ]]; then
  say "5/5  Checking every 20 minutes from now on"
  if [[ "$(uname)" == "Darwin" ]]; then bash scripts/install_mac.sh; else bash scripts/install_linux_cron.sh; fi
else
  say "5/5  Skipped the schedule (--no-schedule)"
fi
echo
echo "Done. Dashboard: $DIR/data/report.html   (open it any time: .venv/bin/python -m towerwatch report --open)"
