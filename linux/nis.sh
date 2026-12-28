#!/bin/bash
# Nis Media Extractor në Linux. Mjetet ruhen te ~/.local/share/media-extractor.
R="$(cd "$(dirname "$0")" && pwd)"
if ! command -v python3 >/dev/null || ! command -v curl >/dev/null; then
  echo "Duhen python3 dhe curl. Në Ubuntu ose Debian: sudo apt install python3 curl"; exit 1
fi
export MX_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/media-extractor"
mkdir -p "$MX_HOME"
PYTHONDONTWRITEBYTECODE=1 nohup python3 "$R/app/server.py" "$@" >"$MX_HOME/log.txt" 2>&1 </dev/null &
echo "Media Extractor po hapet në shfletues: http://127.0.0.1:8765"
