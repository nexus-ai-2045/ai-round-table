# AI Round Table 開発・レビュー不変条件

## 運用・プライバシー境界
- `repo-preflight` 手順・ワークフローは再導入しない。
- 差分・コミット・PR 本文に個人ホームパス（`/Users/...`）、秘密情報、対象外の第三者アプリ名を含めない。
- `DeliveryUnknownError` 発生時は自動再送・自動縮退せず、`ClaimBeforeSend` の予約 claim を保持して人間照合ゲートへ送る。

## Python（ブリッジ・記憶DB・合議）不変条件
- すべての `memory_db` / `roundtable_os` 呼び出し箇所で `(LedgerError, LockTimeout)` を捕捉し HTTP `409` JSON を返す。
- 数値入力（スコア・レイテンシ・重要度）は `bool`・非数値型・空文字・`NaN`/`Inf` を拒否し HTTP `400` を返す。
- `LIKE` 検索では `\`, `%`, `_` をエスケープし `ESCAPE '\'` を付与する（FTS5 と日本語部分一致併用を維持）。
- 事前検証（例: `/api/ideas/promote` の `idea_id` 存在・`status == 'open'`・配列型チェック）はディレクトリ作成や `ledger.commit` より前に完了させ、孤児トピックを残さない。
- `human` / `ai` / `system` のアクター分離を維持する（自動採用は `system/consensus` として記録し `human/chair` へ誤帰属させない）。
- 複数行回答の構造化シグナル抽出は、改行潰し・切り捨て前の `rawExcerpt` を使う。
- macOS の `tempfile.mkdtemp()` は `/var` → `/private/var` シンボリックリンクで `export_topic` に弾かれるため必ず `.resolve()` する。

## Swift（Roundtable Deck GUI）不変条件
- 非同期 `fetchTopicDetail(slug:)` 完了時は `viewModel.state.activeSession?.slug == slug` を確認してから代入する。
- 話題切替時（サイドバークリック・`applyLiveState` の slug 変化）は `topicDetail` と `memorySearchResults` の両方をクリアする。
- 送信中は `isDispatching` で送信ボタンと `準備のみ⇄実送信` トグルを無効化し、開始時に即 `dispatchDryRun = true` へ戻す。
- 対立カードの勝案選定は Python `rank_prototype_benchmarks` と同一順（`passed` → 高 `score` → 低 `latencyMs` → 小 `id`）で計算する。
- 日本語タイトルから slug を生成する際は衝突回避の英数字サフィックス（例: `ideaId` 末尾）を付け、失敗時は必ず `magnetStatusText` で通知する。
