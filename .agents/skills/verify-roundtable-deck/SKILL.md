---
name: verify-roundtable-deck
description: "Roundtable Deck（macOS SwiftUI パネル＋Python 常駐ブリッジ）を隔離 fixture ROOT で起動・診断・操作・証拠取得・後片付けする検証手順。Deck GUI や deck_bridge.py / session_collector.py / seat_adapters.py を変更した時に使う。"
---

# Roundtable Deck 検証スキル

実運用の議事録ルートや稼働中 AI チャットには触れず、一時 fixture ROOT と専用ポートだけで検証します。

## 起動（Launch）
1. 一時 ROOT を作り、専用ポート（既定 `18765`）と使い捨てトークンを生成してブリッジを起動します。
   ```bash
   export ROUNDTABLE_DECK_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
   python3 -m roundtable.deck_bridge --root "$FIXTURE_ROOT" --port 18765 &
   BRIDGE_PID=$!
   ```
2. ビルド済みバイナリ（`desktop/RoundtableDeck/.build/debug/RoundtableDeck`）を使います。初回のみ `cd desktop/RoundtableDeck && swift build`。

## Doctor（読み取り専用の事前確認）
操作前に必ず以下で対象インスタンスの正常性を確かめます。
- `curl -sf http://127.0.0.1:18765/api/health` が `{"ok": true, "authRequired": true, ...}` を返すこと。
- 無認証 `GET /api/state` が HTTP `401` を返すこと。
- `git rev-parse HEAD` と `git status --short` を証拠へ記録すること。

## 操作（Drive）
- 一括ヘッドレス E2E: `./scripts/run_headless_e2e.sh`
- 形式検証（12 不変条件）: `python3 scripts/formal_verify_roundtable.py`
- 画面スナップショット 6 状態（`default` / `delivery_gate` / `drawer_memory` / `drawer_conflicts` / `drawer_ideas` / `compact`）: `./scripts/capture_deck_snapshots.sh "$EVIDENCE_DIR/snapshots"`
- 機能別の手順と合格条件は [features/README.md](features/README.md) を参照。

## 証拠（Evidence）
証拠は fixture ROOT の外（例: `/tmp/verify-roundtable-deck-evidence/`）へ保存し、後片付け後も残します。
- `health.json`, `formal_verify.json`, `e2e.log`, `snapshots/deck_*.png`, コミット SHA。

## 後片付け（Cleanup）
- 自分が起動した `$BRIDGE_PID` だけを `kill` する（プロセス名で一括停止しない）。
- `$FIXTURE_ROOT` だけを Python `shutil.rmtree` で削除し、`$EVIDENCE_DIR` は保持する。

## 保守
画面・API・状態遷移を変更したら `/maintain-verification-skill` で機能マップを同期してください。
