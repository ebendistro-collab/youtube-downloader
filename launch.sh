#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$HOME/python-projects/youtube-downloader"
LOG_DIR="$HOME/.youtube-downloader"
mkdir -p "$LOG_DIR"

export PATH="$APP_DIR/.venv/bin:$HOME/.local/bin:$PATH"
if [ -d "$HOME/.deno/bin" ]; then
  export PATH="$HOME/.deno/bin:$PATH"
fi

cd "$APP_DIR"
exec "$APP_DIR/.venv/bin/python" "$APP_DIR/main.py" > "$LOG_DIR/launcher.log" 2>&1
