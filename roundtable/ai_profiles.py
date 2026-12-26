"""AI プロバイダ別の得意分野プロファイルと役割推薦レジストリ。

座長（外ループ）のもとで各AIアプリ（部長）へ役割を配分し、
意見の重み付き集計やGUIバッジ表示で一貫した特性モデルを提供する。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AIProviderProfile:
    provider: str
    display_name: str
    short_badge: str
    strengths: tuple[str, ...]
    preferred_roles: tuple[str, ...]
    consensus_weight: float
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "displayName": self.display_name,
            "shortBadge": self.short_badge,
            "strengths": list(self.strengths),
            "preferredRoles": list(self.preferred_roles),
            "consensusWeight": self.consensus_weight,
            "notes": self.notes,
        }


DEFAULT_AI_PROFILES: dict[str, AIProviderProfile] = {
    "codex": AIProviderProfile(
        provider="codex",
        display_name="Codex",
        short_badge="堅牢実装",
        strengths=(
            "原則から外れない堅牢な実装",
            "内部ブラウザやテスト実行による検証",
            "仕様・型・契約への厳密な準拠",
        ),
        preferred_roles=("implement", "verify", "review"),
        consensus_weight=1.15,
        notes="ChatGPT デスクトップ側のプロジェクト・スレッドとも連携対象。",
    ),
    "claude": AIProviderProfile(
        provider="claude",
        display_name="Claude",
        short_badge="創造設計",
        strengths=(
            "コスト効率の高い創造的かつ堅実な設計・実装",
            "長文コンテキストの統合と構造化",
            "二重送信や境界条件の鋭い指摘",
        ),
        preferred_roles=("design", "implement", "synthesize"),
        consensus_weight=1.15,
        notes="Claude Code Desktop の既存セッションおよびプロジェクト単位の運用に対応。",
    ),
    "gemini": AIProviderProfile(
        provider="gemini",
        display_name="Gemini",
        short_badge="総合統合",
        strengths=(
            "幅広い分野で安定した合格点の品質",
            "複数リポジトリ・長大ログの横断把握",
            "バランス重視の統合案作成",
        ),
        preferred_roles=("orchestrate", "design", "ui_verify"),
        consensus_weight=1.0,
        notes="総合調整・横断ドキュメント・検証補助に向く。",
    ),
    "antigravity": AIProviderProfile(
        provider="antigravity",
        display_name="Antigravity",
        short_badge="総合統合",
        strengths=(
            "オーケストレーション・タスク分解・自律ループ",
            "GUI / E2E / 形式検証をまたぐ統合検証",
            "サブエージェント分担と独立レビュー回収",
        ),
        preferred_roles=("orchestrate", "design", "ui_verify"),
        consensus_weight=1.0,
        notes="Roundtable 全体の進行役・統合担当。",
    ),
    "grok": AIProviderProfile(
        provider="grok",
        display_name="Grok Bot",
        short_badge="高速調査",
        strengths=(
            "検索・最新動向リサーチの速さ",
            "常識や前提を疑う逆張り・挑戦的なアイデア出し",
            "見落としやすいエッジケースの指摘",
        ),
        preferred_roles=("research", "challenger", "ideate"),
        consensus_weight=0.95,
        notes="Claude 席とは独立した枠として扱う。新アイデア抽出と反論チェック担当。",
    ),
    "chatgpt": AIProviderProfile(
        provider="chatgpt",
        display_name="ChatGPT",
        short_badge="対話壁打ち",
        strengths=(
            "内部ブラウザ調査やプロダクト観点の壁打ち",
            "UX・別案の広い探索",
            "人間向け説明と合意形成の補助",
        ),
        preferred_roles=("research", "design", "ux_review"),
        consensus_weight=1.0,
        notes="手動貼付またはプロジェクト単位の対話席として扱う。",
    ),
    "cursor": AIProviderProfile(
        provider="cursor",
        display_name="Cursor",
        short_badge="編集補助",
        strengths=(
            "エディタ密着の局所リファクタ・UI調整",
            "複数ファイル横断の高速な手直し",
        ),
        preferred_roles=("implement", "ui_polish"),
        consensus_weight=0.95,
        notes="UI 磨き込みや差分調整の補助席。",
    ),
    "devin": AIProviderProfile(
        provider="devin",
        display_name="Devin",
        short_badge="自律実装",
        strengths=(
            "長期タスクの自律実装・テスト・PR作成",
            "別 worktree での並列コーディング委任",
        ),
        preferred_roles=("implement", "verify", "review"),
        consensus_weight=1.05,
        notes="隔離ブランチで仕様確定後の実装を任せる候補席。",
    ),
    "muse": AIProviderProfile(
        provider="muse",
        display_name="Muse",
        short_badge="発想構成",
        strengths=(
            "構成案・ストーリー・UXアイデーション",
            "複数案の比較整理と表現の磨き込み",
        ),
        preferred_roles=("ideate", "design", "ux_review"),
        consensus_weight=0.95,
        notes="企画・UX・表現整理の候補席。",
    ),
    "hermes": AIProviderProfile(
        provider="hermes",
        display_name="Hermes",
        short_badge="高速連携",
        strengths=(
            "軽量なタスク中継・調査・補助実行",
            "他席の結果整理と下調べの並列化",
        ),
        preferred_roles=("orchestrate", "research", "implement"),
        consensus_weight=0.95,
        notes="軽量連携・補助エージェントの候補席。",
    ),
    "q": AIProviderProfile(
        provider="q",
        display_name="Q",
        short_badge="クラウドCLI",
        strengths=(
            "CLI・クラウド構成・テスト補助",
            "差分レビューと自動化スクリプト作成",
        ),
        preferred_roles=("implement", "review", "research"),
        consensus_weight=0.95,
        notes="クラウド / CLI 系実装・レビューの候補席。",
    ),
}

_FALLBACK_PROFILE = AIProviderProfile(
    provider="unknown",
    display_name="AI",
    short_badge="汎用席",
    strengths=("汎用壁打ち・意見収集",),
    preferred_roles=("design",),
    consensus_weight=1.0,
    notes="未登録プロバイダの既定プロファイル。",
)


def get_profile(provider: str) -> AIProviderProfile:
    key = (provider or "").strip().lower()
    if not key:
        return _FALLBACK_PROFILE
    if key in DEFAULT_AI_PROFILES:
        return DEFAULT_AI_PROFILES[key]
    return AIProviderProfile(
        provider=key,
        display_name=key.capitalize(),
        short_badge="汎用席",
        strengths=_FALLBACK_PROFILE.strengths,
        preferred_roles=_FALLBACK_PROFILE.preferred_roles,
        consensus_weight=1.0,
        notes=_FALLBACK_PROFILE.notes,
    )


def list_profiles() -> list[dict[str, Any]]:
    return [profile.to_dict() for profile in DEFAULT_AI_PROFILES.values()]


def recommend_assignments(available_providers: list[str], task_kind: str) -> list[dict[str, str]]:
    """利用可能なプロバイダ集合からタスク種別に合う担当順を返す。"""
    role = (task_kind or "design").strip().lower()
    seen: set[str] = set()
    scored: list[tuple[int, float, int, AIProviderProfile]] = []
    for idx, raw in enumerate(available_providers):
        key = (raw or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        profile = get_profile(key)
        try:
            role_rank = profile.preferred_roles.index(role)
            matched = 0
        except ValueError:
            role_rank = len(profile.preferred_roles)
            matched = 1
        scored.append((matched, -profile.consensus_weight, role_rank, profile))

    scored.sort(key=lambda item: (item[0], item[2], item[1], item[3].provider))
    return [
        {
            "provider": p.provider,
            "displayName": p.display_name,
            "shortBadge": p.short_badge,
            "fit": "primary" if matched == 0 and rank == 0 else ("secondary" if matched == 0 else "support"),
            "reason": f"{p.short_badge}: {p.strengths[0]}",
        }
        for matched, _neg_w, rank, p in scored
    ]
