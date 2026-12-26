# 議事録正本と差し替え可能な実行層による開発フロー設計案

ステータス: 提案（2026-12-26 作成、確認日 `2026-12-26`）

## 目的

この文書は、Roundtable Deck の役割を「すべてを 1 つのアプリに閉じ込める場所」ではなく、「外部 Git の議事録正本を扱う薄い窓口」へ整理し、設計合議・並列実装・レビュー・予算配分の全体フローを提案します。実装先をどこに置くべきかという判断を、2025年から2026年の実在ツール調査・研究知見・各社公式規約に基づいて定めます。

## 現状の到達点（Wave 1 から Wave 7）

`ai-round-table` は現在、外部 Git リポジトリ（`minutes/<slug>/`）を SSOT とし、ローカルブリッジ（`roundtable/deck_bridge.py`）と macOS サイドパネル（`desktop/RoundtableDeck/`）が以下を備えています。

- `journal.json` と `specs/spec_vN.md` を中心にした `ledger.commit()` 原子的記録（Wave 1 から 3）
- 送信前予約（`ClaimBeforeSend` / `AtMostOneSend`）と 12 不変条件の形式検証（Wave 4 から 5）
- Provenance-First 記憶 DB（SQLite WAL + FTS5 + 日本語 `LIKE`、Bi-temporal、`human` / `ai` / `system` 分離）、合議判定、3案比較、名指し質問、アイデア昇格（Wave 5 から 6）
- Antigravity / Claude / Codex の実 JSONL 収集、`tldr` 1行要約、`Grok Bot` 分離、`Devin` / `Muse` / `Hermes` / `Q` 候補、採用案の自動下書き、実装依頼プロンプト生成と `/api/impl-result` 返却（Wave 7、PR #27）

`nex-mode` はグローバル規則で常時有効なため、アプリ内にオンオフ切替トグルは追加しません。`.ael/` 検査も現行のまま維持します。

## 3案比較

| 観点 | A案: Deck アプリをハブにする | B案: 議事録（外部 Git SSOT）を正本にする | C案: 実行器中心（Orca / T3 型） |
|---|---|---|---|
| 正本の所在 | Deck アプリのローカル DB や画面状態 | 外部 Git の `minutes/<slug>/`（Markdown / JSON / SQLite 派生物） | 実行ツール内部の worktree / スレッド状態 |
| ツール障害・乗換耐性 | アプリ停止で作業と文脈が止まる | CLI・MCP・Deck・別 IDE のどれからでも再開できる | ベンダー終了やデーモン不調に引きずられる |
| 並列実装と Diff 確認 | すべて自前実装すると保守が重い | 実行と Diff は外部実行層へ委譲する | 並列 worktree・PR 連携が強い |
| 設計合議と決定来歴 | 独自実装が必要 | 既存 `journal.json` と `memory_db` をそのまま使える | 14 製品調査で Git 管理の永続議事録 SSOT を持つものは 0 件 |
| 根拠 | — | [VukanCekic/orca-council](https://github.com/VukanCekic/orca-council) の証跡構成と [nrslib/takt](https://github.com/nrslib/takt) の来歴分離（ともに MIT） | [stablyai/orca](https://github.com/stablyai/orca)、[pingdotgg/t3code](https://github.com/pingdotgg/t3code)、[BloopAI/vibe-kanban](https://github.com/BloopAI/vibe-kanban) |

外部 14 事例（ローカル固定スナップショット 4 件、外部オーケストレータ 6 件、ベンダー実行層 4 件）を確認したところ、実装実行ツールはすべて「並列 worktree や VM、Docker コンテナでエージェントを走らせ、Diff と PR を人間が確認する」操縦盤であり、複数 AI 間の設計議論や決定理由を Git 管理の正本として保持していませんでした。`t3code` の内部イベントログも有限リプレイ窓であり、永続再現はできません。`orca-council` は `.council/` を `.gitignore` 対象にしているため Git 正本には残りません。`BloopAI/vibe-kanban` は商用運営を終了しており、Conductor は非公開ソースです。

## 推奨方針

**B案（議事録を正本）を中核にし、C案（実行器）を差し替え可能なアダプタ層として接続する構成**を推奨します。

- `ai-round-table`（Deck / ブリッジ / CLI）は「設計原本・決定理由・禁止制約・受入条件・結果サマリ」の管理に専念します。
- 重い並列実装・ターミナル管理・Diff 確認・PR 監視を Deck アプリ内に抱え込みません。
- 実行層には固定入力（採用 `Spec vN`、対象リポ、許可スコープ、変更禁止事項、frozen eval コマンド）を渡し、返却物（変更要約、検証証拠、commit SHA または PR URL）だけを `/api/impl-result` で議事録へ戻します。

この境界を守ると、特定の IDE やオーケストレータが停止または方針変更しても、設計原本と過去判断は外部 Git に残ります。

## 全体フロー

```mermaid
flowchart LR
  T["議題作成<br/>(minutes/slug)"] --> S1["独立並列の設計案<br/>(Round 0)"]
  S1 --> R1["匿名相互反証 1回<br/>(低同調役を含む)"]
  R1 --> G1["議事録と採用判断<br/>(Spec vN / ADR)"]
  G1 --> SW["分担計画<br/>(swarm / 許可範囲固定)"]
  SW --> W1["並列実装 worktree A<br/>(Codex / Claude)"]
  SW --> W2["並列実装 worktree B<br/>(Devin / Cursor / takt)"]
  W1 --> EV["決定論的ゲート<br/>(pytest / 形式検証 / AEL)"]
  W2 --> EV
  EV --> RV["別モデル独立レビュー<br/>(最大 1〜2 回)"]
  RV --> RET["結果返却<br/>(/api/impl-result)"]
  RET --> MDB["記憶 DB 同期<br/>(採用・却下・dead ends)"]
  MDB --> ID["改善アイデア抽出<br/>(次議題へ昇格)"]
```

## 役割分担と実装先の選び方

### 設計特化席と実装席の分け方

2025年から2026年の実証研究は、無条件のマルチエージェント議論や多段マネージャー差し戻しを否定しています。

- Choi et al.（2025, [arXiv:2508.17536](https://arxiv.org/abs/2508.17536)）は、複数エージェント議論の改善の大半が多数決由来であり、議論単体の信念推移は期待正解率を上げないと報告しています。
- Wynn et al.（2025, [arXiv:2509.05396](https://arxiv.org/abs/2509.05396)）と Yao et al.（2025, [arXiv:2509.23055](https://arxiv.org/abs/2509.23055)）は、LLM の迎合が早期合意崩壊と精度劣化を招くと示しています。
- Tran & Kiela（2026, [arXiv:2604.02460](https://arxiv.org/abs/2604.02460)）は、思考トークン予算を揃えるとマルチホップ推論では単一エージェントがマルチエージェントと同等以上と示しています。
- Agachan et al.（2026, [arXiv:2609.14767](https://arxiv.org/abs/2609.14767)）は、主観評価でマネージャーが差し戻す階層型はフラット型に劣り、トークン消費が 51.5%、ヘッジ表現が 53% 増えると報告しています。

このため、設計合議と実装分離は**客観検証ゲートがある場合・並列探索・権限と文脈の隔離が必要な場合**に限定します。

| フェーズ | 推奨担当 | 実行形式 | 理由 |
|---|---|---|---|
| 設計発散（Round 0） | Claude / Codex / Antigravity / Grok Bot（独立並列） | 互いの初期案を見ずに提出 | 迎合による早期合意崩壊を避け、盲点を拾う |
| 匿名反証（Round 1） | 低同調の反証役 1 席＋統合役 1 席 | モデル名を伏せて 1 回のみ | `Peacemaker` と `Troublemaker` の混成で生産的対立を保つ（[arXiv:2509.23055](https://arxiv.org/abs/2509.23055)） |
| 採用確定・frozen eval | 人間（座長） | `Spec vN` + 検証コマンド固定 | 外部シグナルのない自己修正を防ぐ |
| 単発・小修正の実装 | 手元の Claude Code または Codex 1 席 | 専用 Git worktree | 文脈受け渡しの情報劣化を避ける（[arXiv:2604.02460](https://arxiv.org/abs/2604.02460)） |
| 並列・中規模の実装 | 第1候補: `codex exec --json` / `claude -p --worktree`、第2候補: `takt` / Antigravity Agent Manager / Devin | タスクごとに独立 worktree とブランチ | 固定入力契約で差し替え可能にする |
| 独立レビュー | 実装者とは別のベンダー/新規コンテキスト 1 席 | 読取専用＋決定論的テスト結果参照 | 主観差し戻しループを作らず 1 回監査で判定 |

### 実装先に対する結論

実装先は 1 製品に固定しません。**既定はローカル CLI（`codex exec --json` と `claude -p --permission-mode dontAsk --worktree`）**とし、ワークフロー強制と形式検証が必要な中規模タスクだけ **MIT の `nrslib/takt`** を第 2 実行層として試す構成が最小コストです。GUI の並列操縦盤が必要になった場合のみ `stablyai/orca` や `pingdotgg/t3code` を横置きし、正本は引き続き `minutes/<slug>/` に残します。

## 収束ルールと停止条件

無駄なトークン消費と劣化ループを止めるため、以下を既定にします。

1. **外部シグナル必須**: テスト結果・型検査・lint・一次 URL 照合など新しい外部シグナルがない自己修正ループは 0 回から 1 回で終了します（Huang et al., 2023, [arXiv:2310.01798](https://arxiv.org/abs/2310.01798)）。
2. **回数上限**: 設計合議は原則「独立発散 1 回 + 匿名反証 1 回 + 統合」。実装修正ループは最大 2 回から 3 回に制限します（Madaan et al., 2023, [arXiv:2303.17651](https://arxiv.org/abs/2303.17651)）。
3. **ラチェット判定**: 評価ハーネスは変更せず固定（frozen）し、改善なら `keep`（commit）、非改善やテスト破損なら即 `discard`（rollback）します（[karpathy/autoresearch](https://github.com/karpathy/autoresearch)、[Anthropic Demystifying Evals](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)）。
4. **劣化検知でエスカレーション**: 連続 2 回で同じ指摘が循環する、または曖昧表現の増加のみになった場合は自動停止して人間へ返します。
5. **必須の来歴記録**: `run_id`、`base_commit`、`eval_harness_version`、`label_to_model`、役割、独立初期案、意見変更の根拠（stance flip）、採否理由、小数派の強い反論（dissent）、ゲート結果（`keep` / `discard`）、消費トークン・時間、次サイクルへの `must_keep` と失敗済み仮説（dead ends）を残します。

## 予算ルーターと無料枠の使い分け

2026-12-26 時点の公式情報で確認した大きな前提変更があります。

- **GitHub Models は 2026-07-30 に完全廃止**されました（[GitHub Models docs](https://docs.github.com/en/github-models)）。
- **Mistral の Free mode** は Vibe / Studio のお試しのみで、API キー呼び出しは HTTP `402` で拒否されます（[Mistral billing docs](https://docs.mistral.ai/admin/billing-usage/billing)）。
- **Cerebras** は恒久無料枠がなく、支払方法登録後の `$5` / 30日トライアルのみです（[Cerebras pricing](https://www.cerebras.ai/pricing)）。
- **Gemini API 無料枠**は入力と応答が改善・学習・人間レビューの対象です（[Gemini API terms](https://aistudio.google.com/docs/terms)）。非公開コードは送信できません。
- **OpenRouter `:free`** は `20 RPM` / `50 req/day`（累計 `$10` 以上購入で `1,000 req/day`）です（[OpenRouter limits](https://openrouter.ai/docs/api_reference/limits)）。下流ホストが学習利用する場合があり、フォールバック配列に有料モデルを混ぜると自動課金されます（[OpenRouter fallbacks](https://openrouter.ai/docs/guides/routing/model-fallbacks)）。
- **Groq Free** は組織単位で制限（個別数値は Console 画面依存のため `Unknown`）で、既定非学習・Data Controls で ZDR 設定が可能です（非 ZDR 時は障害解析や不正調査のため最大 30 日の臨時ログ保持があり得ます。[Groq data docs](https://console.groq.com/docs/your-data)）。
- **ローカル推論（Ollama / LM Studio）**は Apple Silicon 上の Metal/MLX 経路で動作し、外部送信ゼロで非公開コードの要約・一次分類に最適です（[Ollama LICENSE](https://github.com/ollama/ollama/blob/main/LICENSE) MIT / [LM Studio terms](https://lmstudio.ai/app-terms)）。並列実行時のユニファイドメモリ競合が律速です。

| 用途 | 機密度 | 割り当て先 | 制約・注意点 |
|---|---|---|---|
| 公開文書の要約・翻訳・分類 | 低（公開） | Gemini API 無料枠 / OpenRouter `:free` / Groq Free | 秘密情報ゼロ。`:free` フォールバックに有料モデルを入れない |
| 非公開差分の要約・一次チェック | 高（非公開） | Ollama（MLX）/ LM Studio / Groq（ZDR 有効） | ローカルは直列または軽量モデルに抑える |
| 難設計・本実装・最終独立レビュー | 高 | Codex / Claude Code / Antigravity（正規サブスク・Paid API） | 下記公式観測で残量確認し、枯渇時は待機または正規 API へ切替 |
| 将来の一元ルーティング | — | セルフホスト LiteLLM Proxy（コア MIT） | 社外送信ゼロ（[LiteLLM LICENSE](https://github.com/BerriAI/litellm/blob/main/LICENSE)）。`litellm/enterprise/` は商用 |

### サブスク残量の公式観測経路

- Codex: `app-server` JSON-RPC の `account/rateLimits/read` と `account/usage/read`（[Codex app-server docs](https://learn.chatgpt.com/docs/app-server)）
- Antigravity: `agy usage --json` と `/usage`（[Antigravity usage docs](https://antigravity.google/docs/cli/commands/usage.md)。Workspace プランは個人 5h/週次枠が非適用）
- Claude Code: CLI 内の `/usage` / `/stats` / `/statusline`（[Claude Code statusline docs](https://code.claude.com/docs/en/statusline)。外部スクリプト向け公式 JSON API の有無は `Unknown`）

### 規約上の禁止事項

以下は運用設計から完全に除外します。

1. 複数アカウントの作成・回転による無料枠やレート制限の回避（[Google](https://developers.google.com/terms)、[Groq](https://console.groq.com/docs/legal/ai-policy)、[OpenRouter](https://openrouter.ai/terms)、[Mistral](https://legal.mistral.ai/terms/get-started/)、[OpenAI](https://openai.com/policies/terms-of-use/) で禁止）
2. 個人サブスク OAuth 認証情報の非公式プロキシや第三者ハーネス流用（[Claude Code legal docs](https://code.claude.com/docs/en/legal-and-compliance) で Consumer / Commercial 分離を明記）
3. 学習利用される無料枠への非公開コード・認証情報・顧客データの送信

## 借りるものと借りないもの

| 対象 OSS | ライセンス | 借りる設計要素 | 借りないもの |
|---|---|---|---|
| `nrslib/takt` | MIT | 状態遷移 YAML、`answeredBy` / `source` 分離、人間に必ず返す質問 6 分類 | 独自タスク管理を正本にすること |
| `VukanCekic/orca-council` | MIT | 読取専用隔離、伏せ字ブラインド議長、`sealed.json` 対応表保存 | `.gitignore` で履歴を捨てる既定設定 |
| `massgen/MassGen` | Apache-2.0 | Decision Journal と回答 ID バージョニング | 無監督の自動合意投票 |
| `stablyai/orca` | MIT | worktree ストレージ回収の発想、Needs you 集約 UX | 200 超セッションを抱える常駐デーモン構造 |
| `pingdotgg/t3code` | MIT（商標別管理） | hidden Git refs チェックポイント、Portable handoff 上限設計 | 有限リプレイ窓のみのイベント保管、名称・ロゴ |
| `BerriAI/litellm` | MIT（コア） | セルフホスト時の二重リトライ抑止（`max_retries: 0`） | `litellm/enterprise/` 商用機能 |
| `smtg-ai/claude-squad` | **AGPL-3.0** | なし（制約理解のみ） | コード流用（コピー禁止） |

## 主なリスク

1. **worktree 掃除漏れ・誤削除**: 外部オーケストレータ（Orca #21955、Vibe Kanban #1764/#880、TAKT #1999/#2316）で頻発している。自動削除は「マージ済みかつ未コミット変更ゼロ」のときだけ許可し、共有ブランチ保護を必須にします。
2. **承認停止・権限天井**: ヘッドレス実行で承認待ちが埋もれる（Claude Code の親権限天井、Codex #51116、Antigravity パイプ承認）。実行前に `--sandbox` / `--permission-mode` / `--allowedTools` を固定契約化します。
3. **無料枠の機密漏洩・誤課金**: 非公開コードの学習送信と `:free` フォールバックの有料混入を、ルーター設定でハード拒否します。
4. **過剰な討論ループ**: ラウンド上限と外部検証ゲートを外すと、トークン増大と迎合劣化が起きます。

## ユーザーが決める事項

各項目に推奨既定値を置いています。変更したい番号だけ指示してください。

1. **既定の実装実行先**: 推奨既定値は「ローカル CLI（`codex exec --json` / `claude -p --worktree`）＋必要時のみ `takt`」。
2. **Wave 8 の最優先対象**: 推奨既定値は「① `label_to_model` と `dead ends` を含む来歴スキーマ拡張、② `agy usage --json` 残量観測の追加、③ 1クリック実装アダプタ（dry-run 既定）」。
3. **ローカル推論の導入**: 推奨既定値は「Apple Silicon 上に Ollama（Metal/MLX）を入れ、非公開コードの要約・一次チェックだけ逃がす」。実機メモリ容量と許容速度は未計測（`Unknown`）です。
4. **無料 API 枠の用途限定**: 推奨既定値は「Gemini 無料枠と OpenRouter `:free` は公開情報のみに限定し、機密リポには使わない」。
5. **Groq ZDR の有効化有無**: 推奨既定値は「Groq Free を使う場合は Console で ZDR を有効化し、未確認の間は非公開コードを送らない」。
