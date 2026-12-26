# AI Round Table アーキテクチャ & 状態遷移図（Statechart）

本書は、人間座長（外ループ）と各 AI アプリ（部長＝内ループ統括）、内部サブエージェント（部下）、記憶 DB（SQLite + FTS5 + Bi-temporal）、外部 Git 正本（`minutes/`）の全体構造と状態遷移を定義する。

## 1. ライフサイクル状態遷移図（Statechart）

```mermaid
stateDiagram-v2
    [*] --> TopicOpen: 話題作成
    TopicOpen --> DispatchClaimed: 実送信前に journal.json へ予約 (ClaimBeforeSend)
    TopicOpen --> Collecting: 準備のみ / 手動収集

    DispatchClaimed --> DeliveryUnknown: 通信断・タイムアウト (DeliveryUnknownError)
    DeliveryUnknown --> DeliveryGate: 自動再送・自動縮退を禁止
    DeliveryGate --> Collecting: 人間が確認・照合

    DispatchClaimed --> Collecting: 送達成功 (AtMostOneSend)
    Collecting --> CrossAI_QA: @mention / 質問[宛先] 抽出（未回答 blocking あり）
    CrossAI_QA --> Collecting: 名指し質問を次ラウンドのパケットへ注入し回答回収

    Collecting --> ConsensusEval: 全席意見回収・blocking 質問 0 件
    CrossAI_QA --> ConsensusEval: blocking 質問 0 件化

    state ConsensusEval {
        [*] --> CheckUnanimous
        CheckUnanimous --> UnanimousAuto: 全員一致 & blocking 0
        CheckUnanimous --> EmpiricalConflict: 事実・テストで決着可能
        CheckUnanimous --> DesignConflict: 設計トレードオフ
        CheckUnanimous --> PreferenceOrIrreversibleConflict: 好み・破壊的・不可逆
    }

    UnanimousAuto --> AutoAdoptSpec: 根拠付き自動採用 (decision_kind=unanimous_auto)
    EmpiricalConflict --> EmpiricalTieBreak: 再現テスト・一次資料確認
    DesignConflict --> PrototypeArena: 最大3案を試作・実測比較
    PreferenceOrIrreversibleConflict --> WeightedChairQueue: 重み付き集計＋座長裁定待ち

    EmpiricalTieBreak --> AutoAdoptSpec: 勝案の証拠 URI と理由を記録
    PrototypeArena --> AutoAdoptSpec: スコア/レイテンシ勝案を記録
    WeightedChairQueue --> ChairDecision: 座長が決定理由付きで裁定
    ChairDecision --> AutoAdoptSpec

    AutoAdoptSpec --> WorktreeImplement: 隔離 worktree へ受渡し
    WorktreeImplement --> Verified: pytest / 形式検証 / E2E / 画面目視
    Verified --> IdeaBacklog: 改善案・新アイデアを次議題へ昇格可能
    IdeaBacklog --> TopicOpen: 昇格して次トピック起票
    Verified --> Closed: 議事録・記憶DBを確定して完了
    Closed --> [*]
```

## 2. 組織構造・データフロー図（座長 / 部長AI / 部下 / 記憶DB）

```mermaid
flowchart LR
    Chair["人間座長 (Outer Loop)<br/>目的・優先度・不可逆判断"]
    Deck["Roundtable Deck (macOS GUI)<br/>合議レール / 記憶来歴 / 対立・質問 / アイデア"]
    Bridge["deck_bridge.py<br/>ローカル認証・CSRF・排他ロック"]

    subgraph Depts["部長 AI（得意分野プロファイル / 重み付き意見）"]
        Codex["Codex (堅牢実装 / 1.15)<br/>原則準拠・ブラウザ/テスト検証"]
        Claude["Claude (創造設計 / 1.15)<br/>設計・長文統合・境界監査"]
        Gemini["Gemini / Antigravity (総合統合 / 1.0)<br/>横断統括・UI/E2E検証"]
        Grok["Grok (高速調査 / 0.95)<br/>検索・逆張り・新アイデア"]
    end

    Inner["部下サブエージェント (Inner Loop)<br/>試作最大3案・TDD・独立レビュー"]
    MemDB[("SQLite 記憶DB (Provenance-First)<br/>FTS5 + CJK検索 + Bi-temporal + Edges")]
    GitSSOT[("外部 Git 正本 (minutes/)<br/>journal.json / specs/ / learning_notes.md")]

    Chair <--> Deck <--> Bridge
    Bridge <--> Codex & Claude & Gemini & Grok
    Codex & Claude & Gemini & Grok --> Inner
    Bridge <--> MemDB
    Bridge <--> GitSSOT
    MemDB -. "Sleep統合 (非同期エッジ生成・減衰)" .-> MemDB
```

## 3. 自動進行と座長エスカレーションの境界

| 判定条件 | 遷移先 | 自動進行 | 監査・記録ルール |
| --- | --- | --- | --- |
| 未回答の `blocking=true` 名指し質問が 1 件以上 | `CrossAI_QA` (`awaiting_answers`) | 不可 | 回答時に `answers` エッジと `source_uri` を保存 |
| 同意席が 2 席以上・異論 0・blocking 質問 0 | `UnanimousAuto` (`unanimous_auto_ready`) | 可 | `decision_kind='unanimous_auto'` と理由・根拠 URI を必須記録 |
| 事実・性能・不具合原因の食い違い | `EmpiricalTieBreak` | 検証後可 | テスト結果・一次ソース URI を記録 |
| 設計トレードオフの食い違い | `PrototypeArena`（最大3案） | 実測後可 | 通過有無・スコア・レイテンシで決定論的に勝案を選定 |
| 不可逆変更・破壊的操作・UX の好み | `WeightedChairQueue` | 不可（座長待ち） | 重み付き票と各案の弱点を提示し、座長理由を必須記録 |

## 4. 追跡可能性（Provenance）の保証

1. **人間と AI の厳密な分離**: `actor_type` を `human` / `ai` / `system` に DB CHECK 制約で固定。
2. **根拠なき決定の拒否**: `decisions` は空でない `rationale` と 1 件以上の `evidence_uris` が必須。
3. **履歴の非破壊（Bi-temporal）**: 仕様更新や記憶訂正は上書き削除せず `valid_to` と `superseded_by`・`supersedes` エッジで連鎖を保持。
4. **送達不明時の再送禁止**: `DeliveryUnknownError` は絶対に自動再送・自動縮退せず、`ClaimBeforeSend` の claim を保持したまま人間照合ゲートへ送る。
5. **新アイデアの自己改善循環**: 各席の `改善案:` / `新アイデア:` / `IDEA:` を抽出し、ワンクリックで新規議題（`inspired_by` エッジ付き）へ昇格できる。
