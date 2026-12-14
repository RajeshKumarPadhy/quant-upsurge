#!/bin/bash
# Installs the 09:10 weekday launchd job (paper mode). Re-run after moving the repo.
# For live trading, edit the plist's ProgramArguments to add <string>--live</string> after <string>run</string>.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/Library/LaunchAgents/com.quantman.algos.plist"
mkdir -p "$REPO/logs" "$HOME/Library/LaunchAgents"
sed "s#__REPO__#$REPO#g" "$REPO/scripts/com.quantman.algos.plist" > "$DEST"
launchctl unload "$DEST" 2>/dev/null || true
launchctl load "$DEST"
echo "Installed $DEST. The engine will start at 09:10 IST on weekdays (your Mac must be on and awake; set its timezone to IST)."
