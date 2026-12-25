#!/usr/bin/env bash
set -euo pipefail

# Swift RoundtableDeck <-> Python deck_bridge 完全ヘッドレス E2E テスト
SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TMP_ROOT="$(mktemp -d /tmp/roundtable-e2e-XXXXXX)"
PORT="${ROUNDTABLE_E2E_PORT:-18765}"
ROUNDTABLE_DECK_TOKEN="${ROUNDTABLE_DECK_TOKEN:-$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')}"
export ROUNDTABLE_DECK_TOKEN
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

# 4. SSOT 側へ neku_mode 役割パケット・Spec v1・learning_notes・handoff が永続化され、
#    無認証要求の拒否・台帳整合 (Journal.load)・新規 API (discover/bind/collect) が機能することを検証
cd "$SCRIPT_DIR"
PYTHONPATH="$SCRIPT_DIR" python3 - "$TMP_ROOT" "$PORT" "$ROUNDTABLE_DECK_TOKEN" <<'PY'
import json, pathlib, sys, urllib.error, urllib.request
root = pathlib.Path(sys.argv[1])
port = sys.argv[2]
token = sys.argv[3]
tdir = root / "minutes" / "e2e-topic"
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

# 無認証 POST は 401 で拒否されること
unauth = urllib.request.Request(
    f"http://127.0.0.1:{port}/api/collect",
    data=json.dumps({"topicSlug": "e2e-topic"}).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
try:
    urllib.request.urlopen(unauth, timeout=2)
    raise AssertionError("expected 401 without token")
except urllib.error.HTTPError as exc:
    assert exc.code == 401, f"expected 401, got {exc.code}"

# 認証付き discover / bind-seat / collect
def api_call(method, path, body=None):
    headers = {"X-Roundtable-Token": token}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=3) as resp:
        return json.loads(resp.read().decode("utf-8"))

disc = api_call("GET", "/api/discover-sessions?limit=5")
assert disc["ok"] is True and isinstance(disc["sessions"], list)
bound = api_call("POST", "/api/bind-seat", {
    "topicSlug": "e2e-created-topic",
    "provider": "codex",
    "threadRef": "11111111-2222-3333-4444-555555555555",
    "windowHint": "e2e",
})
assert bound["ok"] is True
coll = api_call("POST", "/api/collect", {"topicSlug": "e2e-created-topic"})
assert coll["ok"] is True
detail = api_call("GET", "/api/topic-detail?slug=e2e-topic")
assert detail["ok"] is True and detail["latestSpecVersion"] == "v1"

# AtMostOneSend: 同一 idempotencyKey の二重送信は HTTP 409 で拒否されること
first_disp = api_call("POST", "/api/dispatch", {
    "topicSlug": "e2e-created-topic", "prompt": "dup test", "providers": ["claude"],
    "dryRun": False, "idempotencyKey": "e2e-idem-1",
})
assert first_disp["ok"] is True
dup_req = urllib.request.Request(
    f"http://127.0.0.1:{port}/api/dispatch",
    data=json.dumps({
        "topicSlug": "e2e-created-topic", "prompt": "dup test", "providers": ["claude"],
        "dryRun": False, "idempotencyKey": "e2e-idem-1",
    }).encode("utf-8"),
    headers={"X-Roundtable-Token": token, "Content-Type": "application/json"},
    method="POST",
)
try:
    urllib.request.urlopen(dup_req, timeout=3)
    raise AssertionError("expected 409 duplicate idempotencyKey")
except urllib.error.HTTPError as exc:
    assert exc.code == 409, f"expected 409, got {exc.code}"

# E2E 新規話題は git root として commit 済みなので Journal.load で LedgerDirtyError が起きないこと
from roundtable.journal import Journal
from roundtable.paths import ensure_topic
j = Journal.load(ensure_topic(root, "e2e-created-topic"))
assert j.data["round"] >= 1
print("E2E_SSOT_VERIFIED:", item["topic_slug"], "actions=", actions, "receipts=", len(item["receipts"]))
PY

echo "HEADLESS_E2E_ALL_PASSED"
