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
  if [[ -d "$TMP_ROOT" ]]; then
    python3 -c 'import shutil, sys; shutil.rmtree(sys.argv[1], ignore_errors=True)' "$TMP_ROOT" || true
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

# 4. SSOT 側へ neku_mode 役割パケット・Spec v1・learning_notes・handoff が永続化されたことを検証
python3 - "$TMP_ROOT/minutes/e2e-topic" <<'PY'
import json, pathlib, sys
tdir = pathlib.Path(sys.argv[1])
queue = json.loads((tdir / "scratch" / "deck_dispatch_queue.json").read_text(encoding="utf-8"))
assert len(queue) == 1
item = queue[0]
assert item["topic_slug"] == "e2e-topic"
assert item["require_ael_check"] is True
assert len(item["role_packets"]) == 3
assert len(item["receipts"]) == 3

spec_v1 = tdir / "specs" / "spec_v1.md"
assert spec_v1.exists(), "spec_v1.md not created"
learning = tdir / "learning_notes.md"
assert learning.exists(), "learning_notes.md not created"

journal = json.loads((tdir / "journal.json").read_text(encoding="utf-8"))
actions = [a["action"] for a in journal.get("human_actions", [])]
assert "workspace.adopt" in actions
assert "workspace.learn" in actions
assert "workspace.handoff_impl" in actions
print("E2E_SSOT_VERIFIED:", item["topic_slug"], "actions=", actions, "receipts=", len(item["receipts"]))
PY

echo "HEADLESS_E2E_ALL_PASSED"
