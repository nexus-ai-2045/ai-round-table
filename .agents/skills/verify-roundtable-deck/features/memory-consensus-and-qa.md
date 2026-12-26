# 記憶DB・合議判定・3案比較・名指し質問・アイデア昇格

対象: `roundtable/memory_db.py`, `roundtable/consensus.py`, `roundtable/ai_profiles.py`, `roundtable/deck_bridge.py`, `desktop/RoundtableDeck/`

## 合格条件
1. **アクター分離と根拠必須**: `GET /api/topic-detail?slug=<slug>` の `memory.actorCounts` が `human` / `ai` / `system` を正しく区別し、`allowAutoAdopt=true` の自動採用が `human/chair` へ二重計上されない。空 `rationale` / 空 `evidenceUris` の決定は HTTP `400` で拒否される。
2. **日本語・特殊文字検索**: `GET /api/memory/search?q=日本語` がヒットし、`q=%` や `q=_` で無関係レコードが誤一致しない。`BridgeClient.searchMemory` は `+` を `%2B` へエンコードする。
3. **blocking 質問ゲート**: 未回答 `blocking=true` の名指し質問がある間、`POST /api/consensus/evaluate` は `stage=awaiting_answers`, `autoProceed=false` を返す。回答後に全席一致（2 席以上・重複 `seatId` 排除）なら `autoProceed=true` となる。
4. **対立カード・最大 3 案比較**: 4 案目追加・解決済み対立への再解決・不正 `strategy`・`NaN`/`bool`/配列スコアは HTTP `400` で拒否される。勝案選定は `passed` → 高 `score` → 低 `latencyMs` → 小 `id`。
5. **アイデア昇格と孤児防止**: 不正・既昇格 `ideaId` の `POST /api/ideas/promote` は HTTP `400` を返し、`minutes/<new_slug>/` を作成しない。
6. **GUI 切替整合**: 話題切替時に `topicDetail` と `memorySearchResults` がクリアされ、詳細ドロワー 5 タブ（`Spec` / `記憶・来歴` / `対立・質問` / `アイデア` / `受渡・学習`）が `default` / `compact` 両幅であふれない。

## 検証コマンド
- `pytest -q tests/test_memory_db.py tests/test_consensus_and_questions.py tests/test_deck_bridge.py`
- `python3 scripts/formal_verify_roundtable.py`（12 不変条件 `PASS`）
- `./scripts/run_headless_e2e.sh`（`HEADLESS_E2E_ALL_PASSED`）
- `./scripts/capture_deck_snapshots.sh /tmp/verify-deck-snaps`（`drawer_memory` / `drawer_conflicts` / `drawer_ideas` / `compact` を目視）
