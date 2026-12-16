# Roundtable OS（`ai-round-table` 統合版）詳細設計書 v2.0

更新日：2026-12-16。ステータス：**次期統合設計ドラフト（他 AI との詳細設計レビュー用）**。

> [!NOTE]
> **正本との位置づけ**：現行の責務・完了条件は [ROADMAP.md](../ROADMAP.md)、議題ワークスペースの画面・業務状態の現行正本は [topic-workspace-design.md](../topic-workspace-design.md) です。本書はこれらと矛盾せず、既存の [README.md](../../README.md) / `roundtable/` 資産を中核として、複数 AI の適材適所運用・`pstack × neku-mode` 進行・判断/学習停止ゲート・2層評価・外部知識基盤（`nexus-memory-graph`）連携を統合するための**次期詳細設計ドラフト**であり、`main` での実装済み・実機受入済みを主張するものではありません。

---

## 1. スコープ・原則・システム境界

### 1.1 5つの不変原則
1. **唯一の正本（Single Source of Truth）**：すべての議題・回答・評価・裁定・学習記録は外部 Git 管理の `minutes/<topic>/` に集約する。新しい並行 DB や常駐デーモンを正本にしない（既存 [journal.py](../../roundtable/journal.py) の `FileLock` + `ledger` による原子的 RMW を維持）。
2. **人間座長による明示裁定**：AI の全会一致や高スコアで自動採用・自動実装・自動マージを行わない。
3. **「下ごしらえ（AI Prep）」と「人間裁定（Human Verdict）」の厳密分離**：AI が行った調査・複数案・自動評価・学習抽出と、人間が行った評価・採否・理由を、データ構造上も UI 上も明確に分けて 1 本の鎖（ID 参照）で追跡する。
4. **二重実装の禁止**：外部知識の収集・ファクトチェック・連想グラフは `nexus-memory-graph` へ委譲し、本リポジトリに複製しない。
5. **壊れにくい段階縮退**：どの AI アダプタや外部 MCP が落ちても、円卓のコア（Git 正本＋手動リレー Tier 3）は停止せず継続できる。

### 1.2 `nexus-memory-graph` との責務境界

| 領域 | Roundtable OS（こちら：`ai-round-table`） | `nexus-memory-graph`（別プロジェクト：外部知識基盤） |
|---|---|---|
| **所有する責務** | 複数 AI 合議、`pstack × neku-mode` 進行エンジン、判断・学習の停止ゲート UI、2層評価（AI 評価 × 人間評価）、隔離実装（`worktree` 受渡し）、プロジェクト固有の正本（`minutes/<topic>/` と `sqlew`） | 書籍（Kindle）・漫画・論文・YouTube・X・AI 公式リリース・GitHub の取り込み、信頼度 Tier / ファクトチェック、時間軸、連想グラフ、睡眠統合、ひらめきエンジン（SQLite + ローカル MCP） |
| **禁止事項（二重実装防止）** | 外部メディア収集・ファクトチェック基盤・連想グラフ・睡眠統合を自前実装しない | `pstack` 進行エンジン・合議制・学習ゲート UI・プロジェクト議事録を自前実装しない |
| **連携方式** | 下ごしらえ（Prep）と学習カード（`teach`）生成時に **ローカル MCP クライアントとして読取り呼び出し** | ローカル MCP サーバーとして知識・信頼度 Tier・連想リンクを返す |

---

## 2. 全体アーキテクチャ

```mermaid
flowchart TB
    subgraph L1["第1層：統合コックピット UI（座長デッキ）"]
        DECK["全AI稼働・残枠バー（Claude / Codex / Antigravity / Cursor / Grok / ChatGPT）"]
        TRACK["下ごしらえ ⇄ 人間裁定 追跡タイムライン"]
        GATE_UI["停止ゲート画面（二案比較・2層評価・裁定・学習カード）"]
        VOICE["音声入力（Kanary CLI ローカルIPC）"]
        VOICE --> TRACK
    end

    subgraph L2["第2層：進行エンジン（pstack × neku-mode × takt ワークフロー）"]
        NEKU["neku-mode ルーター（調査 / 設計 / 実装 / 修正 / レビュー）"]
        STOP["人間停止ゲート制御<br/>① 判断ゲート（必須停止）<br/>② 学習ゲート（選択停止 / 後で学ぶ棚）"]
        NEKU --> STOP
    end

    subgraph L3["第3層：プロジェクト固有の正本 ＆ 設計意図メモリ（ai-round-table × sqlew）"]
        SSOT["外部Git ROOT: minutes/<topic>/<br/>minutes.md / journal.json / seats.json / spec_vN.md / learning_notes.md"]
        MEM["プロジェクト設計意図メモリ（sqlew MCP）<br/>採用理由・却下案・禁止制約の自動想起"]
        SSOT <--> MEM
    end

    subgraph EXT["外部知識基盤（nexus-memory-graph / ローカルMCP）"]
        NMG["書籍・漫画・論文・YouTube・X・公式リリース・GitHub<br/>信頼度Tier / ファクトチェック / 時間軸 / 連想グラフ / ひらめき"]
    end

    subgraph L4["第4層：2層評価エンジン"]
        AIEVAL["AI 自動評価（テスト/Lint + 別AI interrogate クロスレビュー）"]
        HEVAL["人間評価 ＆ 裁定（納得感・採否・人間理由・却下案）"]
        AIEVAL --> HEVAL
    end

    subgraph L5["第5層：全AI実行・接続バックエンド（SeatAdapter 層）"]
        T3["Tier A-1: T3 Code (t3 thread CLI / MCP) ＋ Orca (複数アカウント・残枠・worktree)"]
        BUS["Tier A-2: agmsg (WAL SQLite) ＋ 既存 claude_socket / codex_queue / Grok・Cursor ACP"]
        DESK["Tier B/C: ChatGPT (Shortcuts / T3 MCP) ＋ 手動リレー縮退 (relay_tier3)"]
    end

    L1 <--> L2
    L2 <--> L3
    L2 <--> L4
    L2 -. "Prep / teach 時のみ MCP 読取り" .-> EXT
    L3 <--> L5
    L4 <--> L3
```

---

## 3. データモデル詳細仕様（既存 `ai-round-table` 後方互換拡張）

既存の [journal.py](../../roundtable/journal.py)・[schema.py](../../roundtable/schema.py)・[packet.py](../../roundtable/packet.py) の契約を壊さずに拡張します。また、議題ワークスペース設計（[topic-workspace-design.md](../topic-workspace-design.md)）の `human_actions` 追記方針および作業中 MVP 候補の `workspace.adopt` / `workspace.result` 契約と整合させます。

### 3.1 外部 Git ROOT のディレクトリ構造
```text
<ROOT>/minutes/<slug>/
├─ minutes.md              # 人間向け議事録（git 管理・既存）
├─ journal.json            # invocations + human_actions + conflicts（git 管理・既存拡張）
├─ seats.json              # 参加席メタ・provider・tier・thread_ref（git 管理・既存拡張）
├─ specs/                  # 【新規】確定した採用仕様の版管理（git 管理）
│  ├─ spec_v1.md           #   workspace.adopt で生成・不変（改訂時は v2 を新規作成）
│  └─ spec_v2.md
├─ learning_notes.md       # 【新規】確定・復習済みの学習カード集約（git 管理）
├─ scratch/                # 席の生出力 JSON（git 管理外・既存）
└─ snapshot/               # 席へ配布した固定スナップショット（git 管理外・既存）
```

### 3.2 契約 A：意見 JSON スキーマ v2（`schema.py` 後方互換拡張）
既存の必須フィールド（`invocation_id`, `participant`, `opinion`, `claims` 1件以上）はそのまま維持し、**オプショナルフィールド**として `ai_eval`・`learning_cards`・`external_refs` を追加します。旧クライアントがこれらを返さなくてもバリデーションを通過します。

```json
{
  "schema_version": 2,
  "invocation_id": "inv-20261216-001",
  "participant": "grok",
  "role": "interrogate",
  "opinion": "## リスク指摘（Markdown）...",
  "claims": [
    {
      "claim": "T3 Code の CLI 経由なら個別プロトコル保守を大幅に削減できる",
      "evidence_type": "source",
      "evidence": "pingdotgg/t3code docs/user/outside-agents.md L44-59"
    }
  ],
  "ai_eval": {
    "target_ref": "inv-20261216-000",
    "objective_checks": {
      "tests": "not_run",
      "spec_gaps": ["delivery-unknown 時の再照合フローが未定義"]
    },
    "strengths": ["既存 journal.json の原子的マージ契約を壊さない"],
    "risks": [
      {
        "severity": "high",
        "summary": "T3 Code サーバー未起動時のフォールバック経路が明示されていない",
        "mitigation": "health() 失敗時に既存 Tier A-2 / Tier 3 へ自動縮退する"
      }
    ],
    "score_hint": 4.2
  },
  "learning_cards": [
    {
      "card_id": "lc-outbox-01",
      "title": "なぜ Outbox パターンを使うと1つのAIがハングしても全体が止まらないのか",
      "why_it_matters": "並列AI運用で停止ボタンが効かなくなる事故を防ぐ基本設計のため",
      "explanation": "指示受付と外部AI呼び出しを分離し、別レーンのワーカーで処理する...",
      "difficulty": "medium",
      "related_knowledge_refs": ["nmg://node/outbox-pattern"]
    }
  ],
  "external_refs": [
    {
      "source": "nexus-memory-graph",
      "uri": "nmg://node/outbox-pattern",
      "trust_tier": "T1_primary",
      "excerpt": "T3 Code 01_architecture.md による EventSink / EffectWorker 分離"
    }
  ]
}
```

- **バリデーション規則（`schema.py`）**：
  - `claims` が空配列なら従来通り即エラー（「同意します」だけの応答を構造的に排除）。
  - `ai_eval` が存在する場合：`strengths` / `risks` は配列、`score_hint` は `1.0〜5.0` の範囲内。**`score_hint` は参考値であり自動採用ロジックには一切使用禁止**。
  - `learning_cards` が存在する場合：各要素に `title` / `why_it_matters` / `explanation` が非空文字列で必須。

### 3.3 契約 B：`journal.json` の `human_actions` 拡張
既存の append-only `human_actions`（`id` 一意性・原子的マージ規約）に従い、以下のアクション群を定義します。

| action 名 | 用途 | 主なフィールド |
|---|---|---|
| `workspace.adopt`（既存/候補拡張） | 人間裁定・採用版 `Spec vN` 確定 | `id`, `spec_version` (`v1`), `text`, `reason`, `response_ids`, `rejected_alternatives[]`, `constraints[]`, `sqlew_sync_status`, `at` |
| `workspace.evaluate`（新規） | 人間評価の記録（裁定前・実装後どちらも可） | `id`, `target_ref` (invocation / spec / result ID), `verdict` (`adopt \| adopt_with_notes \| revise \| reject`), `satisfaction` (`1..5`), `rationale`, `at` |
| `workspace.learn`（新規） | 学習カードに対する人間の状態遷移 | `id`, `card_id`, `source_invocation_id`, `status` (`understood \| queued_for_later \| deep_dive_requested`), `memo`, `at` |
| `workspace.gate`（新規） | 停止ゲートの確認・解除証跡 | `id`, `gate_type` (`decision \| learning`), `trigger_reason`, `resolution` (`approved \| revised \| deferred`), `linked_action_id`, `at` |
| `workspace.handoff_impl`（新規） | 採用版 `Spec vN` の隔離実装への受渡し記録 | `id`, `decision_id`, `spec_version`, `target_repo`, `worktree_branch`, `provider`, `allowed_scope`, `acceptance_criteria[]`, `at` |
| `workspace.result`（既存/候補拡張） | 実装差分・検証結果の回収記録 | `id`, `decision_id`, `handoff_id`, `summary`, `evidence`, `commit_sha`, `ai_review_invocation_id`, `at` |

### 3.4 契約 C：状態機械（3軸の独立管理）
単一の完了フラグにせず、以下の **3軸** を独立管理して「下ごしらえ」と「人間裁定」の混線を防ぎます。

1. **トピック進行ステージ（導出状態）**：
   `intake`（起票）→ `prep_running`（AI 下ごしらえ中）→ `gate_waiting`（人間停止ゲート待ち）→ `spec_adopted`（採用版 `vN` 確定）→ `impl_running`（隔離実装中）→ `verify_waiting`（最終評価・受入待ち）→ `closed`（完了）
2. **席ごとの依頼状態（既存 [journal.py](../../roundtable/journal.py) の前進のみ状態機械をそのまま維持）**：
   `prepared` → `delivered` → `output-received` → `validated` → `merged` / `failed`（および曖昧時の `delivery-unknown`：自動再送禁止）
3. **版整合状態（実装結果と最新裁定のズレ検知）**：
   - `spec_v1` に基づく実装進行中に人間が `spec_v2` を採決した場合、過去の結果は消さず **`stale (v1 実装 / v2 未反映)`** として明示表示する。

---

## 4. `pstack × neku-mode` 進行エンジン詳細仕様

### 4.1 議題タイプ別の自動モード選択（`neku-mode`）
`pstack` の既定作業入口である `poteto-mode` を、人間座長の合議制・学習ゲート向けに拡張した進行プリセットを **`neku-mode`** と定義します。起票時に人間が選んだ（または自動推定された）議題種別に応じて、`pstack` のスキル群とロール割当を自動適用します。

| 議題タイプ | 自動注入される `pstack` 要素 | 推奨ロール編成（例） | 必須停止ゲート |
|---|---|---|---|
| **設計・アーキテクチャ** | `sharpen` → `architect` + `why` → `interrogate` → `teach` | Claude（構造設計）＋ Antigravity（コード横断）＋ Grok（逆張り）＋ ChatGPT（UX視点） | 判断ゲート（設計採用）＋ 学習ゲート |
| **調査・技術選定** | `how` + `why` → `bro`（平易化）→ `teach` | Antigravity（広域調査）＋ Grok（最新動向）＋ `nexus-memory-graph` MCP | 学習ゲート（前提理解）＋ 方針判断 |
| **実装・機能追加** | `poteto-mode`（隔離 `worktree`）→ `interrogate`（別 AI レビュー） | Codex / Cursor / Claude Code（実装）＋ 別 AI（クロスレビュー） | 実装前の範囲確認 ＋ 結果受入 |
| **不具合修正** | `how`（原因特定）→ 再現テスト → 修正 → `teach`（再発防止学び） | Codex / Claude Code（原因・修正）＋ Grok（見落とし点検） | 根本原因の学習カード ＋ 受入 |
| **再開・キャッチアップ** | `ketchup` + `recall` | 任意1席（変更点・判断待ち・未消化学習カードの要約） | なし（観測専用） |

### 4.2 停止ゲート（Human Stop Gates）の発火条件

- **① 判断ゲート（Decision Gate：必ずブロック停止）**
  - 以下いずれかに該当する場合、AI は次フェーズ（実装・外部送信・設定変更）へ自動遷移できない：
    1. 複数席の提案にトレードオフ・相反する主張がある（`claims` 対立）
    2. `ai_eval.risks` に `severity: "high"` の未解決リスクがある
    3. 破壊的変更（DB スキーマ・公開 API・認証・権限・課金・外部送信）を含む
    4. `spec_vN` が未採用（`workspace.adopt` 記録が存在しない）
- **② 学習ゲート（Learning Gate：既定は非ブロッキング提示、重要時のみ選択停止）**
  - 発火条件：新規アーキテクチャ／未経験ライブラリ導入／複雑なバグ根本原因の特定／人間が `teach` 要求。
  - UI アクションは3択：
    - `[理解した]` → `workspace.learn(status="understood")` を記録し `learning_notes.md` へ昇格
    - `[もっと詳しく (teach)]` → `pstack:teach` + `bro`（専門語噛み砕き）＋ `nexus-memory-graph` 連想リンクで追加解説を生成
    - `[後で学ぶ棚へ]` → `workspace.learn(status="queued_for_later")` で作業を止めずにサイドバーの「後で学ぶ」へ積む

---

## 5. 外部連携 ＆ `SeatAdapter` 詳細インターフェース

### 5.1 外部 MCP 連携契約（2系統・フェイルオープン）

1. **`nexus-memory-graph` MCP（読取り専用外部知識基盤）**
   - 呼出タイミング：**Prep パケット生成前**（関連知識の自動添付）および **`teach` 学習カード生成時**（既読書籍・論文・過去メモとの連想リンク付与）。
   - 期待する抽象ツール群（向こう側の実装名にマッピング）：
     - `search_knowledge(query, min_trust_tier?, limit?) -> KnowledgeHit[]`
     - `get_associations(node_id, depth?) -> AssociationEdge[]`
     - `verify_claim_context(claim_text) -> FactCheckHint`
   - **障害時挙動（Fail-Open）**：未起動・タイムアウト（既定 3 秒）の場合は「外部知識未参照」と記録し、円卓の進行自体は止めない。

2. **`sqlew` MCP（プロジェクト設計意図メモリ）**
   - 呼出タイミング：
     - **読取り**：Prep 開始時に `suggest` / `constraints` を呼んで既存 ADR・禁止制約をスナップショットへ添付。
     - **書込み**：人間が `workspace.adopt` を確定した直後に、決定内容・理由・却下案・制約を冪等登録（記録 ID で重複防止）。
   - **障害時挙動**：書込み失敗時は `journal.json` の `sqlew_sync_status: "pending"` とし、Git 正本への保存自体は成功させる（後から再同期可能）。

### 5.2 `SeatAdapter` 共通 Protocol（全 AI 統合層）
既存の [relay.py](../../roundtable/relay.py)（`send / poll / close`）を拡張し、全 AI バックエンドを統一規格で扱います。

```python
class SeatAdapter(Protocol):
    provider: str           # "t3code" | "orca" | "agmsg" | "codex" | "claude" | "grok" | "cursor" | "antigravity" | "chatgpt" | "manual"
    tier: int               # 1: CLI/IPC/ACP, 2: OS公式連携(Shortcuts), 3: 手動リレー
    capabilities: set[str]  # {"list_seats", "send", "poll", "collect", "usage", "worktree"}

    def health(self) -> AdapterHealth: ...
    def usage_status(self) -> UsageHint | None: ...          # 残枠・レート制限観測（T3/Orca/SafeResume）
    def list_seats(self) -> list[SeatCandidate]: ...
    def dispatch(self, seat: SeatRef, packet: FrozenPacket) -> DispatchReceipt: ...
    def poll_status(self, receipt: DispatchReceipt) -> InvocationStatus: ...
    def collect(self, receipt: DispatchReceipt) -> CollectedResponse | None: ...
    def close(self) -> None: ...
```

#### プロバイダ接続の優先順位と縮退ルール
1. **Tier A-1（最優先・一括バックエンド）**：
   - **`T3CodeAdapter`**：`t3 thread start / send --wait --json / configure --provider <p>` をラップ。これ 1 本で **Claude Code / Codex / Antigravity / Grok / Muse / ACP** と **Usage 監視**・**Worktree**・**スマホ承認**を一括カバー。
   - **`OrcaAdapter`**：複数アカウント切替や重い並列 Worktree 実装が必要なタスクを委譲。
2. **Tier A-2（直接ローカル接続・既存資産＆軽量床）**：
   - `CodexQueueAdapter`（既存 [codex_queue.py](../../roundtable/codex_queue.py)）
   - `ClaudeSocketAdapter`（既存 [claude_socket.py](../../roundtable/claude_socket.py)）
   - `AcpAdapter`（既存 [relay_grok.py](../../roundtable/relay_grok.py) を共通化して **Grok / Cursor (`cursor-agent acp`)** を両対応）
   - `AgmsgAdapter`（WAL SQLite 共有床経由で CLI 群へ配信）
   - `AntigravityHttpAdapter`（`ConversationService` ローカル HTTP+JSON）
3. **Tier B / C（デスクトップ補完・安全フォールバック）**：
   - `ChatGPTShortcutsAdapter`（macOS `shortcuts run` または T3 Code OAuth MCP 経由）
   - `ManualTier3Adapter`（既存 [relay_tier3.py](../../roundtable/relay_tier3.py)）
- **縮退ルール（既存 [relay.py](../../roundtable/relay.py) の鉄則を維持）**：
  - 「未送信が確定したエラー（`health()` NG、起動失敗など）」のみ自動で下位 Tier へ縮退する。
  - **送達成否が曖昧な場合（`DeliveryUnknownError`）は絶対に自動再送・自動縮退せず停止して人間確認へ戻す**。

---

## 6. 段階的実装ロードマップ

| Phase | 対象モジュール | 主な成果物・完了条件（DoD） |
|---|---|---|
| **Phase 1: コア契約・ねくモード・2層評価** | `roundtable/schema.py`, `journal.py`, `packet.py`, `neku_mode.py`(新規) | 意見 JSON v2 バリデータ、`human_actions` 拡張、`neku-mode` パケット生成、単体テスト＋既存回帰テスト全通過 |
| **Phase 2: `SeatAdapter` 統一 ＆ `T3CodeAdapter`** | `roundtable/adapters/`(新規), `relay.py` | 既存3席（Codex/Claude/Grok）を `SeatAdapter` 化＋`T3CodeAdapter`（`t3 thread`）実装。1議題に3〜5 AI 混在で送受信一巡を確認 |
| **Phase 3: 外部 MCP 連携（`nexus-memory-graph` / `sqlew`）＆ 隔離実装** | `roundtable/mcp_bridge.py`(新規), `handoff_impl.py`(新規) | Prep / `teach` 時の `nexus-memory-graph` 読取り（3秒タイムアウトで Fail-Open）、`workspace.adopt` 時の `sqlew` 冪等同期、`worktree` 実装受渡しと `stale` 検知 |
| **Phase 4: 統合コックピット UI ＆ `Kanary` 音声起票** | ローカル Web UI（`chat-panels` 参考）＋ `Kanary` CLI 連携 | 全AI残枠バー・下ごしらえ/人間裁定2ペイン・学習カード棚・音声起票が1画面で動作 |

---

## 7. 他 AI と詳細設計を詰めるためのレビュー論点リスト（Open Questions）

この設計書を他の AI（Claude / Codex / Grok / ChatGPT）へ渡す際、特に以下の 6 点について批判的レビュー（`interrogate`）と代替案を募ることを推奨します：

1. **T3 Code 依存度と二重管理リスク**：
   - `T3CodeAdapter` を主力（Tier A-1）にすると接続保守は激減するが、スレッド履歴が「T3 Code 側の DB」と「`ai-round-table` の `minutes/<topic>/`」の 2 箇所に存在する。T3 Code 側は「一時作業机（揮発しても可）」と割り切る設計で破綻しないか？
2. **意見 JSON v2 の肥大化とモデル遵守率**：
   - `claims` + `ai_eval` + `learning_cards` + `external_refs` を 1 回の応答 JSON に全部求めると、モデルによっては JSON 崩れや中身が薄くなるリスクがある。**「本回答（opinion + claims）」と「学習カード抽出 / クロスレビュー」は別 invocation に分けるべきか、1 回にまとめるべきか？**
3. **`nexus-memory-graph` MCP からの注入量制御（コンテキスト汚染防止）**：
   - 外部知識基盤から大量のノードを引くとプロンプトが肥大化して発散する。トークン上限・信頼度 Tier 足切り（例：`T1/T2` のみ、最大 5 件・計 1,500 トークン以内）の適正値は？
4. **学習ゲートの UX バランス**：
   - 毎回止まると開発テンポが落ち、逆に全く止まらないとブラックボックス化する。「必須停止」と「後で学ぶ棚（バッジ）」の境界条件をどう数値化・ルール化すべきか？
5. **`sqlew` との同期競合・削除/改訂時の整合性**：
   - 人間が `Spec v1` を `v2` に改訂したとき、`sqlew` 側の旧 Decision を `superseded` 状態へ更新する正確な契約と、オフライン時の再同期キュー設計はどうすべきか？
6. **Phase 1〜2 の最小垂直スライス（最初の 1 週間で実機検証する範囲）**：
   - どこまで削ぎ落とせば、最初の 1 週間で「実プロジェクトの 1 議題を 3 AI 以上で合議 → 下ごしらえ評価 → 学習カード → 人間裁定 → 実装」まで一巡できるか？
