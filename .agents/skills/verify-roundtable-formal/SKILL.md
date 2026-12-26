---
name: verify-roundtable-formal
description: "Roundtable Deck の12個の核心不変条件（送達不明時の再送禁止・事前予約ClaimBeforeSend・二重送信防止AtMostOneSend・破損キュー保護・ゲート分離・台帳整合・Spec版ズレ検知・複数リポAEL厳格集約・人間AI分離・決定根拠必須・blocking質問停止・Bi-temporal非破壊履歴）を、有界 BFS 状態空間検査（1〜8）および実コード差分検証（1〜12）で確認する。roundtable_os.py / deck_bridge.py / seat_adapters.py / neku_mode.py / memory_db.py / consensus.py を変更した時に使う。"
---

# Roundtable Deck 形式検証

## ツール選択理由
この環境には Java Runtime が未導入のため、TLA+ / TLC を標準構成では動かせません。代わりに **ゼロ依存の Python 3 有界 BFS 状態空間検査＋実コード差分検証**（`scripts/formal_verify_roundtable.py`）を採用し、開発機と CI の双方で 1 コマンド・数秒以内に再実行できます。

## 検証する 12 の不変条件と検証範囲
### 有界 BFS 状態空間検査＋実コード差分検証（1〜8）
1. **NoRetryOnDeliveryUnknown**: `relay.DeliveryUnknownError` と `seat_adapters.DeliveryUnknownError` を同一クラスに統一し、送達不明時に自動再送・自動縮退しません（二重投稿・会話分裂を防止）。
2. **ClaimBeforeSend**: 実送信（`dryRun=false`）時は送信前に `journal.json` へ予約 claim を commit します（送信直後クラッシュ時の記録消失を防止）。
3. **AtMostOneSend**: 同一 `idempotencyKey` の二重送信を HTTP `409` で拒否します（再起動・二度押しによる二重投入を防止）。
4. **NoSilentQueueOverwrite**: `deck_dispatch_queue.json` が破損していれば送信前に fail-closed 停止し上書きしません（未処理依頼の消失を防止）。
5. **GateSeparation**: 送達確認ゲートは `delivery-unknown` がある時だけ、採用判断ゲートは `validated` / `merged` がある時だけ有効化します（誤承認・採用不能を防止）。
6. **LedgerCleanAfterMutation**: 通常更新後は `Journal.load` が `LedgerDirtyError` を起こさず、外部編集（dirty）時は fail-closed で停止します（無断改ざんの見逃しを防止）。
7. **SpecMonotonicAndStaleDetected**: 採用 `Spec vN` の版番号は逆行せず、古い版に紐付いた worktree 受渡しは必ず `stale=True` と判定されます（古い仕様のままの実装採用を防止）。
8. **StrictMultiRepoAel**: 複数リポのうち 1 件でも未構成・取得不可・失敗・dirty があれば、全体判定を `passed` にしません（未検証リポの誤合格を防止）。

### 実コード差分検証（9〜12 / Wave 5 追加）
9. **HumanAiActorSeparation**: `memory_db` は不正な `actor_type` を拒否し、`human` / `ai` / `system` の分離を保持します（AI 発話やシステム自動採用の座長判断混入を防止）。
10. **DecisionProvenanceRequired**: `record_decision` は空の `rationale` および空の `evidence_uris` を拒否します（理由・根拠なきブラックボックス決定を防止）。
11. **BlockingQuestionBlocksAutoProceed**: 未回答の `blocking=true` 名指し質問が 1 件以上ある場合、`evaluate_round_consensus` は絶対に `autoProceed=True` を返しません（未解決論点を飛ばした暴走実装を防止）。
12. **BiTemporalNoSilentLoss**: `supersede_event` および `consolidate_memory` は過去イベントを削除せず、`valid_to` と `superseded_by`・`supersedes` エッジを保持します（判断履歴のサイレント消失を防止）。

## 実行方法（1 コマンド）
```bash
python3 scripts/formal_verify_roundtable.py
```
構造化出力が必要な場合:
```bash
python3 scripts/formal_verify_roundtable.py --json
```

## 上限・仮定・対象外
- **モデル上限**: 2 席、キュー長最大 2、Spec 最大 v2、複数リポ AEL 行列 `7×7×4`（196 通り）。
- **対象外**: OS プロセス殺害中の電源断、実ネットワークのパケット遅延、複数ホスト間の時計ずれ、GUI レイアウト、Swift 側の `NSWorkspace` / `AXUIElement` 呼び出し。
- **同期対象**: `roundtable/roundtable_os.py`, `roundtable/deck_bridge.py`, `roundtable/seat_adapters.py`, `roundtable/neku_mode.py`, `roundtable/memory_db.py`, `roundtable/consensus.py`。
- **最終同期ベース**: `2393a9f36542fad25100225d8b4524b8fd26a836`（Wave 5 拡張）。

## 失敗時の切り分けと保守
- 違反が出た場合は `[不変条件名]` と最短手順 `path` を読み、**実コードのバグかモデル側の仮定ずれか**を先に切り分けます。合格させるために不変条件を弱めてはいけません。
- 状態遷移・キュー・採否・AEL・記憶DB・合議の仕様を意図的に変更した後は `/maintain-formal-verification-skill` を使って検査と同期コミットを更新します。
- 近接する 2 つ目の候補: `roundtable/journal.py` の並行 `_merge_invocations` と `roundtable/handoff.py` の再試行禁止契約。
