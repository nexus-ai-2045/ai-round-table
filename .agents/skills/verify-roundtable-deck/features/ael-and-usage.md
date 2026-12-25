# 複数リポ AEL 厳格集約・残量 Optional 表示

## Sub-features
- 複数リポ並列 `ael check --json --no-daemon` 集約（`passed` / `passed_dirty` / `incomplete` / `failed`）
- `ProviderUsage.usedPercent: Int?`（未取得は `0%` ではなく `--`）
- `quota`（枠）と `context`（文脈）の区分表示・80% 以上警告

## How to get to it (user POV)
- ヘッダーの AEL バッジと最下部フッター「利用状況」から確認する。

## Driving it with RoundtableDeck headless E2E
- `pytest -q tests/test_neku_mode.py tests/test_roundtable_os_and_adapters.py tests/test_deck_bridge.py`
- `desktop/RoundtableDeck/.build/debug/RoundtableDeck --self-test`

## Gotchas
- 混在構成（ローカルパスあり＋`path: None`）は常に `incomplete` と判定され、`passed` にはならない。
- Codex SQLite の `auto_compact_limit` は文脈窓指標でありサブスク残量には使わない。
