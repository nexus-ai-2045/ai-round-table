#!/usr/bin/env bash
set -euo pipefail

# Swift RoundtableDeck <-> Python deck_bridge 完全ヘッドレス E2E テスト
SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP_ROOT="$(mktemp -d /tmp/roundtable-e2e-XXXXXX)"
PORT="${ROUNDTABLE_E2E_PORT:-18765}"
BRIDGE_PID=""

cleanup() {
  if [[ -n "$BRIDGE_PID" ]] && kill -0 "$BRIDGE_PID" 2>/dev/null; then
    kill "$BRIDGE_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

# 1. ダミーの外部議事録 ROOT を準備
mkdir -p "$TMP_ROOT/minutes/e2e-topic"
cat > "$TMP_ROOT/minutes/e2e-topic/minutes.md" <<'MD'
# E2E テスト議題
Swift と Python ブリッジの実通信を検証します。
MD
cat > "$TMP_ROOT/minutes/e2e-topic/seats.json" <<'JSON'
{
  "codex": {"participant": "codex", "title": "Codex 実装席", "transport": "codex-queue"},
  "claude": {"participant": "claude", "title": "Claude 設計席", "transport": "claude-socket"}
}
JSON
cat > "$TMP_ROOT/minutes/e2e-topic/journal.json" <<'JSON'
{
  "round": 1,
  "invocations": {
    "inv-1": {"participant": "codex", "round": 1, "state": "delivered"},
    "inv-2": {"participant": "claude", "round": 1, "state": "merged"}
  }
}
JSON

# 2. Python 常駐ブリッジをヘッドレス起動
cd "$SCRIPT_DIR"
python3 -m roundtable.deck_bridge --root "$TMP_ROOT" --port "$PORT" &
BRIDGE_PID=$!
sleep 0.5

# 3. Swift バイナリから実 HTTP 通信 E2E 検証
cd "$SCRIPT_DIR/desktop/RoundtableDeck"
swift build
.build/debug/RoundtableDeck --self-test
.build/debug/RoundtableDeck --bridge-e2e --bridge "http://127.0.0.1:${PORT}"

# 4. SSOT 側へ neku_mode 役割パケット付きで永続化されたことを検証
python3 - "$TMP_ROOT/minutes/e2e-topic/scratch/deck_dispatch_queue.json" <<'PY'
import json, sys
data = json.loads(open(sys.argv[1], encoding="utf-8").read())
assert len(data) == 1, f"expected 1 queued item, got {len(data)}"
item = data[0]
assert item["topic_slug"] == "e2e-topic"
assert item["require_ael_check"] is True
assert len(item["role_packets"]) == 3
print("E2E_SSOT_VERIFIED:", item["topic_slug"], "packets=", len(item["role_packets"]), "flow=", item["pstack_flow"])
PY

echo "HEADLESS_E2E_ALL_PASSED"
