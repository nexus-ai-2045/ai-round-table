# ai-round-table

**人間が座長を務める、マルチ AI 円卓オーケストレーター。**

API キー不要で、普段使っている AI アプリ（Antigravity / Claude / Codex / Cursor / Grok / Chrome）の**実チャット**を席として束ね、外部 Git リポジトリに議事録（SSOT）と決定ログを残しながら合議・並列実装を進めます。

[![CI](https://github.com/nexus-ai-2045/ai-round-table/actions/workflows/test.yml/badge.svg)](https://github.com/nexus-ai-2045/ai-round-table/actions/workflows/test.yml)
[![version](https://img.shields.io/badge/version-0.4.0-blue)](https://github.com/nexus-ai-2045/ai-round-table)
[![Python](https://img.shields.io/badge/python-3.13%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## 特徴

- **Roundtable Deck（macOS ネイティブ GUI / SwiftUI + AppKit）**: 左 50% に話題・参加席・回答要点・採用判断ゲートを統合し、右側に各 AI アプリの実ウィンドウや該当チャットを切替・スナップします。
- **外部 Git ROOT が唯一の正本（SSOT）**: `minutes/<slug>/` の `journal.json` / `seats.json` / `specs/spec_vN.md` / `learning_notes.md` をすべて `FileLock` + `ledger.commit` で管理し、製品リポジトリを汚しません。
- **安全な実送信と二重送信防止**: 既定は `準備のみ`（`dryRun=true`）。`実送信` は、確認画面で見せた宛先・本文と送る内容が一致した時だけ進み（`reviewedDigest`、違えば HTTP `409`）、送信前に `journal.json` へ予約 claim を commit（`ClaimBeforeSend`）、同一 `idempotencyKey` の二重送信を HTTP `409` で拒否（`AtMostOneSend`）、送達不明（`DeliveryUnknownError`）は絶対に自動再送・自動縮退せず送達確認ゲートで停止します。
- **ローカル自動収集・正直な残量表示**: Claude / Codex / Antigravity のローカル JSONL を read-only で自動発見・要点収集します。送った依頼がある席は、本文の末尾に付けた依頼 ID の後の回答だけを数えます。残量は未取得を `0%` に丸めず `--` で表示し、`quota`（利用枠）と `context`（文脈窓）を明確に区別します。
- **複数リポ `.ael/` 厳格集約**: 1 話題に紐付く複数リポジトリを並列検査し、未構成・失敗・dirty を区別して集約します。
- **Provenance-First 記憶DB（SQLite + FTS5 + 日本語部分一致 + Bi-temporal）**: `human` / `ai` / `system` の厳密分離、理由・根拠 URI 必須の決定来歴、非破壊の履歴置換、Sleep 統合エッジ生成を提供します。
- **合議エンジン・3案比較・名指し質問・アイデア昇格**: 未回答の `blocking` 質問がある間は自動進行を停止し、全席一致のみ自動採用可能。設計対立は最大 3 案の試作ベンチマークで比較でき、`改善案:` はワンクリックで次議題へ昇格できます。全体図は [アーキテクチャ & 状態遷移図](docs/ARCHITECTURE_STATECHART.md) を参照してください。

---

## クイックスタート

### 1. Roundtable Deck（macOS GUI）

前提: macOS 14+、Command Line Tools（Swift 6+）、Python 3.13+

```bash
git clone https://github.com/nexus-ai-2045/ai-round-table.git
cd ai-round-table

# 議事録用の外部 Git ルートを指定して起動（常駐ブリッジ＋Deck パネルを同時起動）
./scripts/run_deck.sh /path/to/your-minutes-root

# macOS アプリバンドル（dist/RoundtableDeck.app）をビルド
./scripts/build_deck_app.sh
```

> ウィンドウの自動スナップを使う場合のみ、macOS の「システム設定 → プライバシーとセキュリティ → アクセシビリティ」でアプリを許可してください。未許可時は安全に手動確認ガイドへ縮退します。

### 2. Python CLI（クロスプラットフォーム）

```bash
# 導入（推奨）
uv tool install "$(pwd)"

# 1. 議題を作成
ai-round-table new-topic my-topic --topic "設計レビュー" --participants codex,grok --root /path/to/your-minutes-root

# 2. 席へ配布（既定 Tier 3 手動貼付 / --tier 1 で実搬送）
ai-round-table dispatch my-topic --participant codex --root /path/to/your-minutes-root

# 3. 状態確認・裁定して閉じる
ai-round-table status my-topic --root /path/to/your-minutes-root
ai-round-table close my-topic --verdict "採用案" --root /path/to/your-minutes-root
```

運用手順の詳細は [Macの席への受渡し](docs/operations/mac-handoff.md) と [担当への返却](docs/operations/coordinator-followup.md) を参照してください。

---

## アーキテクチャ

```text
Roundtable Deck (SwiftUI / AppKit, 127.0.0.1 + X-Roundtable-Token)
        │  Origin 拒否 / Host 制限 / POST JSON 強制 / 15秒ポーリング
        ▼
roundtable/deck_bridge.py (stdlib ThreadingHTTPServer)
        ├─ roundtable/roundtable_os.py      採否 Spec vN・学習棚・worktree 受渡し・ledger.commit 統合
        ├─ roundtable/memory_db.py          SQLite 記憶DB（FTS5+LIKE・Bi-temporal・決定来歴・対立/質問/アイデア）
        ├─ roundtable/consensus.py          合議判定・@mention/改善案抽出・最大3案ベンチマーク比較
        ├─ roundtable/ai_profiles.py        プロバイダ別の得意分野・役割推薦・重み付き集計係数
        ├─ roundtable/session_collector.py  Claude / Codex / Antigravity ローカル JSONL 自動発見・収集
        ├─ roundtable/seat_adapters.py      Tier 1 実送信 (claude_socket / CodexAppServerRelay / GrokAcpRelay) → Tier 3 安全縮退
        ├─ roundtable/neku_mode.py          役割パケット展開・複数リポ並列 .ael/ 厳格集約
        └─ roundtable/journal.py / ledger.py  既存台帳（改ざん検知・状態機械・排他ロック）
```

---

## 検証

```bash
# 全ユニットテスト
pytest -q

# 形式検証（有界 BFS 1〜8 + 実コード差分検証 1〜12 / 12 不変条件）
python3 scripts/formal_verify_roundtable.py

# 設計の約束（送信の安全と、部品どうしの禁止した依存。正本は .ael/、AEL 0.3.0 で確認）
AEL_NO_DAEMON=1 ael check --strict

# Swift ↔ Python ヘッドレス E2E 検証（認証・台帳整合・二重送信防止・収集・詳細API）
./scripts/run_headless_e2e.sh

# UI スナップショット 6 状態撮影
./scripts/capture_deck_snapshots.sh /tmp/roundtable-deck-snapshots
```

プロジェクト固有の検証スキル:
- `.agents/skills/verify-roundtable-formal/SKILL.md`（形式検証）
- `.agents/skills/verify-roundtable-deck/SKILL.md`（Deck GUI・ブリッジ検証）
- `.agents/skills/verify-roundtable/SKILL.md`（読取り export / Tk 画面検証）

---

## 制約・スコープ

- `Roundtable Deck` GUI は macOS ネイティブ専用です（Python CLI / ブリッジはクロスプラットフォーム対応）。
- `CMUX` 搬送は廃止済みです。
- `claude-socket` は macOS/Linux の同一 OS ユーザー内のみ対応（実験的）。
- Codex アプリで対象スレッドが編集中（`active writer` ロック中）の場合は、安全に Tier 3 手動貼付待機へ縮退します。

## ライセンス

[MIT](LICENSE)
