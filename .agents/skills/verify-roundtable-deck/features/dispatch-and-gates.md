# 分散送信・事前予約・ゲート分離

## Sub-features
- 認証付き `POST /api/dispatch`（`dryRun: true/false`, `idempotencyKey`）
- 送信前 claim 予約（`ClaimBeforeSend`）と二重送信拒否（`AtMostOneSend`, HTTP `409`）
- 送達確認ゲート（橙）と採用判断ゲート（緑）の分離表示
- 破損キュー fail-closed 停止（HTTP `500`）

## How to get to it (user POV)
- 左パネル下部の送信欄で席チェック・`準備`/`実送信` 切替を選び「分散送信」を押す。
- 回答確定・回収後は緑の「採用判断ゲート」、送達不明発生時は橙の「送達確認ゲート」が出る。

## Driving it with RoundtableDeck headless E2E
- `./scripts/run_headless_e2e.sh`
- `python3 scripts/formal_verify_roundtable.py --json`

## Gotchas
- 実送信（`dryRun: false`）は `thread_ref` 未紐付けや Codex GUI 側の `active writer` ロック時に安全に Tier 3（手動貼付待機）へ縮退する。
- `DeliveryUnknownError` は絶対に自動再送・自動縮退されない。
