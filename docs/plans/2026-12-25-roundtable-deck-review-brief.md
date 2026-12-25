# Roundtable Deck MVP 設計ブラッシュアップ用レビューブリーフ (2026-12-25)

> **ブランチ**: `feat/roundtable-deck-mvp`（`origin/main` ベース）  
> **目的**: Antigravity / Claude / Codex (ChatGPT) / Cursor / Grok / Chrome の各公式 GUI を活かしながら、左側の統合パネル（1 セッション合議・並列実行・残量管理）＋右側の仮想タブ（折り紙スタック）で開発を回す `Roundtable Deck` の設計を、複数 AI 間の実会議でブラッシュアップするための共有資料です。

---

## 1. 実装済み範囲（`feat/roundtable-deck-mvp`）

### フロントエンド（macOS ネイティブ：SwiftUI + AppKit）
- `desktop/RoundtableDeck/Sources/RoundtableDeck/`
  - **2 カラム・左 50% ワイド ⇄ 細身切替**：左レールに「話題（ワークスペース）一覧（複数リポ対応・`＋` 新規話題作成）」、右メインに「選択中話題の参加席のみを動的表示する折り紙タブ」「Chrome 実プロファイル自動検出（`Local State` 読取）」「人間判断ゲート（採用フォーム・引用リレー）」「1 セッション統合入力欄」
  - **WindowMagnet (`WindowMagnet.swift`)**：左パネルの右端へ対象アプリをスナップ配置、`AXFullScreen` 解除＋`AXPosition` 読み戻し確認、`AXTitle` による該当リポウィンドウ優先選択、`windowDidResize` 追従
  - **内蔵検証**：`--self-test`、`--bridge-e2e`、`NSHostingView` オフスクリーン自動スナップショット

### バックエンド（Python 標準ライブラリ中心・常駐ローカル HTTP ブリッジ）
- `roundtable/deck_bridge.py`：`127.0.0.1:8765` で SSOT 投影・ディスパッチ・採否・学習棚・`worktree` 受渡し・引用リレー・新規話題・アダプタ/残量 API を 1〜5ms で提供
- `roundtable/neku_mode.py`：`pstack × nex-mode`（`nexus-ai-skills` 由来の `SKILL.md` 動的参照＋プレイブック対応、設計 / 調査 / 実装 / レビュー・修正 / マージ / PR）別の役割パケット自動展開と `ael check`（[ael.sh](https://ael.sh)）決定論的仕様チェック
- `roundtable/seat_adapters.py`：6 プロバイダ＋`ManualTier3SeatAdapter` 統一層（`PreflightUnavailableError` のみ安全縮退、`DeliveryUnknownError` は自動再送・自動縮退を禁止）、`agy usage`（60 秒 TTL 非同期キャッシュ）＆ Codex SQLite read-only 残量プローブ
- `roundtable/roundtable_os.py`：意見 JSON v2 検証、人間裁定 `Spec vN` 不変版生成、2 層評価、学習カード棚、隔離 `worktree` 受渡し＋`stale` 版ズレ検知
- `roundtable/mcp_bridge.py`：`nexus-memory-graph`（3 秒 Fail-Open 読取り）＆ `sqlew`（冪等同期・オフライン時 `pending`）。

---

## 2. 先行事例リポ（`Hummingbird` / `orca` / `t3code`）から反映済みの教訓

参照固定台帳：`docs/references/github-snapshots.md`（9 リポ）

- **話題とタブの厳密一致**（`t3code`）：無関係なアプリを固定タブに出さず、選択中話題の参加席だけをタブ化
- **AX 座標設定の読み戻し確認＋フルスクリーン解除**（`Hummingbird` / 実機検証）：`AXFullScreen=true` 時は解除待ち後に座標設定し、反映有無を `AXPosition` で再確認
- **残量取得の非同期キャッシュ化**（`orca` / `t3code`）：`/api/state` をブロックしない 60 秒 TTL バックグラウンド更新（`agy usage` 同期呼出しによる 2 秒超遅延を実測で発見・解消済み）

---

## 3. 実会議でブラッシュアップしたい設計論点（5 点）

1. **単一ウィンドウ型アプリ（Claude.app / ChatGPT・Codex）の該当チャット自動切替の最適解**
   - Antigravity / Cursor は複数ウィンドウの `AXTitle` 一致で特定リポウィンドウへ切替可能だが、Claude.app / ChatGPT.app は 1 ウィンドウ内に全チャットが入る。
   - **論点**：既存の `claude_socket.py` / `codex_queue.py` によるセッション ID 固定＋裏通信を主軸にしつつ、GUI 側の「該当チャット表示」をどこまで自動化すべきか（ディープリンク / サイドバー検索 / 手動ガイド表示の境界）？
2. **Outbox ワーカー（キュー → 実席ライブ送信・回収）の安全境界**
   - 現状は `dry_run=True` で `scratch/deck_dispatch_queue.json` 記録まで。
   - **論点**：壁打ち・読取り依頼は「ライブ自動送信」、破壊的操作（実装・worktree 書込み・外部送信）は「判断ゲート停止」とする境界を、`deck_bridge.py` と既存 `handoff.py` の間でどう契約化すべきか？
3. **複数リポジトリ横断セッションでの `.ael/` 制約チェック集約設計**
   - 1 議題が 2〜3 リポを参照する場合、`ael check` は各製品リポ側で並列実行し、結果要約だけを外部 Git ROOT の `minutes/<slug>/` へ集約する設計でよいか？
4. **残量プローブの拡充方針（Claude / Cursor / Grok）**
   - 現在 Antigravity（`agy usage`）と Codex（SQLite）は実装済み。Claude / Cursor / Grok について、壊れにくく課金・規約上の問題がないローカル残量取得手段はあるか、あるいは未取得（`--`）のままにすべきか？
5. **左 50% 画面の認知負荷最小化（削るべき要素／強化すべき要素）**
   - 左 50% の画面情報量（話題レール＋折り紙タブ＋判断ゲート＋参加席一覧＋統合入力欄＋利用上限バー）で、日常開発のメイン画面として削るべき要素／強化すべき要素は何か？
