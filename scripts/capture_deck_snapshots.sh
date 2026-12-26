#!/usr/bin/env bash
set -euo pipefail

# Roundtable Deck 全UI状態のスナップショット自動撮影スクリプト（ビジュアル検証ループ用）
OUT_DIR="${1:-/tmp/roundtable-deck-snapshots}"
SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

mkdir -p "$OUT_DIR"
cd "$SCRIPT_DIR/desktop/RoundtableDeck"
swift build

BIN=".build/debug/RoundtableDeck"
for fixture in default delivery_gate drawer_memory drawer_conflicts drawer_ideas compact; do
  "$BIN" --fixture "$fixture" --snapshot "${OUT_DIR}/deck_${fixture}.png"
done

echo "All snapshots captured in: $OUT_DIR"
ls -lh "$OUT_DIR"