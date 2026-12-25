#!/usr/bin/env bash
set -euo pipefail

# Roundtable Deck 統合ランチャー（Python 常駐ブリッジ + Swift マグネットパネル）
ROOT_DIR="${1:-}"
PORT="${ROUNDTABLE_DECK_PORT:-8765}"
ROUNDTABLE_DECK_TOKEN="${ROUNDTABLE_DECK_TOKEN:-$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')}"
export ROUNDTABLE_DECK_TOKEN
SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

BRIDGE_PID=""
cleanup() {
  if [[ -n "$BRIDGE_PID" ]] && kill -0 "$BRIDGE_PID" 2>/dev/null; then
    kill "$BRIDGE_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if [[ -n "$ROOT_DIR" ]]; then
  echo "[Deck] Starting Python bridge on 127.0.0.1:${PORT} (root=${ROOT_DIR})..."
  python3 -m roundtable.deck_bridge --root "$ROOT_DIR" --port "$PORT" &
  BRIDGE_PID=$!
  sleep 0.4
else
  echo "[Deck] Starting in fixture preview mode (pass --root path as arg 1 to bind live minutes)"
fi

cd "$SCRIPT_DIR/desktop/RoundtableDeck"
swift build
.build/debug/RoundtableDeck --bridge "http://127.0.0.1:${PORT}"
