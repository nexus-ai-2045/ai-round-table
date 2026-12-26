# Roundtable Deck (macOS Native Magnet Sidepanel MVP)

左側に縦長固定の **Roundtable Deck（司令塔）** を配置し、右側に本物の各 AI デスクトップアプリ（Antigravity / Claude / ChatGPT / Cursor / Grok Bot）をマグネット連動させて 1 セッション合議・並列実行を行う macOS ネイティブフロントエンドです。

## 構成

- **フロント（Swift / SwiftUI + AppKit）**：`desktop/RoundtableDeck/`
  - `WindowMagnet.swift`：左パネルの右隣へ対象アプリウィンドウをスナップ（`AXUIElement` / `NSWorkspace`、権限なし時は前面化へ安全縮退）
  - `DeckView.swift`：プロバイダバー・複数リポ＆`pstack` モード切替・参加席スレッド一覧・人間判断ゲート・1セッション統合コンポーザー・利用上限/リセット期限バー
  - `BridgeClient.swift`：Python 常駐ローカルブリッジへの高速非同期クライアント
- **常駐ローカルブリッジ（Python 標準ライブラリのみ）**：`roundtable/deck_bridge.py`
  - `127.0.0.1:8765` で待機し、外部 Git ROOT（`minutes/`）の SSOT を 1〜5ms で JSON 投影・キュー記録

## 使い方

### 1. 起動（プレビューまたは実議事録 ROOT 接続）
```bash
# フィクスチャでUI確認のみ
./scripts/run_deck.sh

# 外部の議事録 Git ROOT に接続して起動
./scripts/run_deck.sh /path/to/minutes-root
```

### 2. ビジュアル検証ループ（全UI状態の自動スナップショット撮影）
```bash
./scripts/capture_deck_snapshots.sh /tmp/roundtable-deck-snapshots
```

### 3. テスト
```bash
# Swift 側内蔵セルフテスト
cd desktop/RoundtableDeck && swift build && .build/debug/RoundtableDeck --self-test

# Python ブリッジ結合テスト
python3 -m pytest -q tests/test_deck_bridge.py
```
