# ローカルセッション発見・回答収集・詳細ドロワー

## Sub-features
- `GET /api/discover-sessions` による Claude / Codex / Antigravity JSONL 自動発見
- `POST /api/bind-seat` による `seats.json` 紐付けと `window_hint` 投影
- `POST /api/collect` による回答要点・差分収集（送った依頼がある席は依頼 ID の後の回答だけ。まだ無い席は `pending`）
- `GET /api/topic-detail` による Spec vN 本文・worktree 受渡（`stale` 検知）・学習棚表示

## How to get to it (user POV)
- 上部ツールバーの「回答を収集」、未紐付けバッジのメニュー、または「詳細」トグルから開く。

## Driving it with RoundtableDeck headless E2E
- `./scripts/run_headless_e2e.sh`（discover / bind-seat / collect / topic-detail と `Journal.load` 整合を検証）
- `./scripts/capture_deck_snapshots.sh /tmp/verify-roundtable-deck-evidence/snapshots`

## Gotchas
- Claude JSONL で `cwd` が欠落している場合は親ディレクトリ名を露出させず `repoName: ""` を返す。
- 操作後の `fetchState(activeSlug:)` は選択中の議題と UI 状態（幅・詳細開閉・残量展開・フィルタ）を維持する。
