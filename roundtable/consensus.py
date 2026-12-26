"""合議判定エンジン・構造化シグナル抽出・最大3案プロトタイプ比較。

設計原則:
- 未回答の blocking 名指し質問が 1 件でもあれば絶対に自動進行しない
- 全席一致（agree >= 2、異論 0、blocking 0）の自明な合意だけ自動採用可能
- 事実・テストで決着する対立は empirical_tiebreak、設計トレードオフは prototype_arena（最大3案）、
  好み・不可逆変更は weighted_chair（座長裁定待ち）へ安全に振り分ける
"""
from __future__ import annotations

import math
import re
from typing import Any

from .ai_profiles import get_profile

_MENTION_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\[(?P<blk>BLOCKING)\]\s*)?@(?P<to>codex|claude|gemini|antigravity|grok|chatgpt|cursor|chair)\s*[:：]\s*(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
_JA_Q_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\[(?P<blk>BLOCKING)\]\s*)?質問\s*\[(?P<to>codex|claude|gemini|antigravity|grok|chatgpt|cursor|chair)\]\s*[:：]\s*(?P<q>.+?)\s*$",
    re.IGNORECASE,
)
_IDEA_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:改善案|新アイデア|IDEA)\s*[:：]\s*(?P<idea>.+?)\s*$",
    re.IGNORECASE,
)

_AGREE_HINTS = ("賛成", "同意", "問題なし", "承認", "採用可", "異議なし")
_AGREE_WORD_RE = re.compile(r"\b(?:pass|lgtm|agree)\b", re.IGNORECASE)
_REJECT_HINTS = ("反対", "不可", "拒否", "危険", "ブロック", "同意しない", "同意しません", "賛成しない", "賛成しません", "承認しない", "承認しません", "異議あり", "問題あり")
_REJECT_WORD_RE = re.compile(r"\b(?:ng|reject|block)\b", re.IGNORECASE)
_ALT_HINTS = ("別案", "代替", "提案", "代わりに", "むしろ")
_ALT_WORD_RE = re.compile(r"\balternative\b", re.IGNORECASE)
_CONCERN_HINTS = ("懸念", "注意", "リスク", "未確認", "疑問", "要確認")
_CONCERN_WORD_RE = re.compile(r"\bconcern\b", re.IGNORECASE)
_VALID_STANCES = frozenset({"agree", "concern", "alternative", "reject", "unknown"})


def infer_stance(text: str, explicit_stance: str | None = None) -> str:
    raw = (explicit_stance or "").strip().lower()
    if raw in _VALID_STANCES and raw != "unknown":
        return raw
    # 構造化マーカーや名指し質問行を立場判定の誤検出から除外する
    filtered_lines = [
        line for line in (text or "").splitlines()
        if not (_MENTION_RE.match(line) or _JA_Q_RE.match(line) or _IDEA_RE.match(line))
    ]
    cleaned = re.sub(r"\[BLOCKING\]", " ", "\n".join(filtered_lines), flags=re.IGNORECASE)
    low = cleaned.lower()
    if any(k in low for k in _REJECT_HINTS) or _REJECT_WORD_RE.search(cleaned):
        return "reject"
    if any(k in low for k in _ALT_HINTS) or _ALT_WORD_RE.search(cleaned):
        return "alternative"
    if any(k in low for k in _CONCERN_HINTS) or _CONCERN_WORD_RE.search(cleaned):
        return "concern"
    if any(k in low for k in _AGREE_HINTS) or _AGREE_WORD_RE.search(cleaned):
        return "agree"
    return "unknown"


def extract_structured_signals(
    text: str,
    *,
    from_actor: str,
    provider: str,
) -> dict[str, Any]:
    """回答テキストから名指し質問・新アイデア・立場を抽出する。"""
    questions: list[dict[str, Any]] = []
    ideas: list[dict[str, Any]] = []
    for line in (text or "").splitlines():
        m = _MENTION_RE.match(line) or _JA_Q_RE.match(line)
        if m:
            qtext = m.group("q").strip()
            blocking = bool(m.group("blk")) or ("[blocking]" in qtext.lower()) or ("要確認" in qtext and "進行不可" in qtext)
            qtext = re.sub(r"\[BLOCKING\]\s*", "", qtext, flags=re.IGNORECASE).strip()
            if qtext:
                questions.append({
                    "fromActorId": from_actor,
                    "fromActorType": "ai",
                    "toActorId": m.group("to").lower(),
                    "questionText": qtext,
                    "blocking": blocking,
                })
            continue
        im = _IDEA_RE.match(line)
        if im:
            body = im.group("idea").strip()
            if body:
                title = body[:48]
                ideas.append({
                    "actorId": from_actor,
                    "actorType": "ai",
                    "provider": (provider or "").strip().lower(),
                    "title": title,
                    "detail": body,
                    "impactScore": 4 if ("自動" in body or "削減" in body or "検証" in body) else 3,
                })
    return {
        "stance": infer_stance(text),
        "questions": questions,
        "ideas": ideas,
    }


def evaluate_round_consensus(
    opinions: list[dict[str, Any]],
    *,
    open_blocking_questions: int = 0,
    conflict_kind_hint: str | None = None,
) -> dict[str, Any]:
    """収集済み意見群と未回答 blocking 質問数から合議段階と自動進行可否を返す。"""
    tally: dict[str, float] = {
        "agree": 0.0,
        "concern": 0.0,
        "alternative": 0.0,
        "reject": 0.0,
        "unknown": 0.0,
    }
    agree_actors: list[str] = []
    dissent_actors: list[str] = []

    # 同一 seatId の重複投稿で全席一致を偽装できないよう、席単位で最新意見に重複排除する
    dedup_ops: dict[str, dict[str, Any]] = {}
    for idx, op in enumerate(opinions or []):
        if not isinstance(op, dict):
            continue
        provider = str(op.get("provider") or "").strip().lower()
        actor = str(op.get("seatId") or provider or f"unknown-{idx}").strip()
        dedup_ops[actor] = op

    unknown_count = 0
    for actor, op in dedup_ops.items():
        provider = str(op.get("provider") or "").strip().lower()
        summary = str(op.get("rawExcerpt") or op.get("summary") or op.get("excerpt") or "")
        stance = infer_stance(summary, str(op.get("stance") or ""))
        weight = get_profile(provider).consensus_weight
        tally[stance] = round(tally.get(stance, 0.0) + weight, 2)
        if stance == "agree":
            agree_actors.append(actor)
        elif stance in {"concern", "alternative", "reject"}:
            dissent_actors.append(actor)
        else:
            unknown_count += 1

    blk = max(0, int(open_blocking_questions))
    total = len(agree_actors) + len(dissent_actors) + unknown_count

    # 不変条件: blocking 質問が残っている間は絶対に autoProceed=False
    if blk > 0:
        return {
            "stage": "awaiting_answers",
            "autoProceed": False,
            "unanimous": False,
            "weightedTally": tally,
            "agreeActors": agree_actors,
            "dissentActors": dissent_actors,
            "recommendedAction": f"未回答の blocking 名指し質問が {blk} 件あります。先に回答を回収してください。",
            "rationale": f"blocking 質問 {blk} 件が未回答のため自動進行を停止（BlockingQuestionBlocksAutoProceed）。",
            "requiresChair": False,
        }

    if total < 2 and not dissent_actors:
        return {
            "stage": "collecting",
            "autoProceed": False,
            "unanimous": False,
            "weightedTally": tally,
            "agreeActors": agree_actors,
            "dissentActors": dissent_actors,
            "recommendedAction": "まだ 2 席以上の有効な意見が揃っていません。回答を収集してください。",
            "rationale": f"有効意見数が {total} 席（最小 2 席未満）のため自動採用は保留。",
            "requiresChair": False,
        }

    if len(agree_actors) >= 2 and not dissent_actors and tally["unknown"] == 0.0:
        return {
            "stage": "unanimous_auto_ready",
            "autoProceed": True,
            "unanimous": True,
            "weightedTally": tally,
            "agreeActors": agree_actors,
            "dissentActors": [],
            "recommendedAction": "全席一致・blocking 質問 0 件のため、Spec 自動採用・実装フェーズへ進行できます。",
            "rationale": f"同意 {len(agree_actors)} 席（重み合計 {tally['agree']}）・異論 0 席・blocking 質問 0 件の自明な合意。",
            "requiresChair": False,
        }

    hint = (conflict_kind_hint or "").strip().lower()
    if hint == "empirical":
        return {
            "stage": "empirical_tiebreak",
            "autoProceed": False,
            "unanimous": False,
            "weightedTally": tally,
            "agreeActors": agree_actors,
            "dissentActors": dissent_actors,
            "recommendedAction": "事実・不具合・性能の食い違いとして再現テストまたは一次資料検証を実行してください。",
            "rationale": f"異論 {len(dissent_actors)} 席（empirical 指定）。議論で決めず実験証拠で決着する。",
            "requiresChair": False,
        }

    if hint in {"preference", "irreversible"} or tally["reject"] > 0.0 and hint != "design":
        return {
            "stage": "chair_escalation",
            "autoProceed": False,
            "unanimous": False,
            "weightedTally": tally,
            "agreeActors": agree_actors,
            "dissentActors": dissent_actors,
            "recommendedAction": "重み付き集計と各案の弱点を添えて、座長（人間）の裁定を待ってください。",
            "rationale": f"反対票({tally['reject']})または不可逆/好み区分({hint or 'auto'})のため座長エスカレーション。",
            "requiresChair": True,
        }

    if dissent_actors:
        return {
            "stage": "prototype_arena",
            "autoProceed": False,
            "unanimous": False,
            "weightedTally": tally,
            "agreeActors": agree_actors,
            "dissentActors": dissent_actors,
            "recommendedAction": "設計トレードオフとして最大 3 案を試作し、スコアとレイテンシ実測で比較してください。",
            "rationale": f"同意({tally['agree']}) vs 異論/別案({round(tally['concern'] + tally['alternative'] + tally['reject'], 2)})。prototype_arena で実測決着を推奨。",
            "requiresChair": False,
        }

    return {
        "stage": "collecting",
        "autoProceed": False,
        "unanimous": False,
        "weightedTally": tally,
        "agreeActors": agree_actors,
        "dissentActors": dissent_actors,
        "recommendedAction": "立場が未確定の意見があります。各席に賛否・懸念・別案の明示を求めてください。",
        "rationale": f"立場未確定の意見（重み {tally['unknown']}）が含まれるため自動進行を保留。",
        "requiresChair": False,
    }


def rank_prototype_benchmarks(prototypes: list[dict[str, Any]]) -> dict[str, Any]:
    """最大3案の試作ベンチマークを決定論的に比較し、勝案と根拠を返す。"""
    if not prototypes:
        raise ValueError("prototypes must not be empty")
    if len(prototypes) > 3:
        raise ValueError("at most 3 prototypes can be compared in one arena")

    def _sort_key(p: dict[str, Any]) -> tuple[int, float, float, str]:
        passed = 0 if p.get("passed") else 1
        raw_score = p.get("score") if p.get("score") is not None else 0.0
        if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
            raise ValueError("prototype score must be a finite number")
        score_val = float(raw_score)
        if not math.isfinite(score_val):
            raise ValueError("prototype score must be finite")
        lat = p.get("latencyMs")
        if lat is None:
            latency_key = float("inf")
        else:
            if isinstance(lat, bool) or not isinstance(lat, (int, float)) or not math.isfinite(float(lat)):
                raise ValueError("prototype latencyMs must be a finite number")
            latency_key = float(lat)
        return (passed, -score_val, latency_key, str(p.get("id") or ""))

    ranked = sorted(prototypes, key=_sort_key)
    winner = ranked[0]
    lat_str = f", latency={winner['latencyMs']}ms" if winner.get("latencyMs") is not None else ""
    rationale = (
        f"勝案 {winner.get('id')} ({winner.get('label', '')}): "
        f"passed={bool(winner.get('passed'))}, score={winner.get('score')}{lat_str}"
    )
    return {
        "winner": winner,
        "ranked": ranked,
        "rationale": rationale,
    }


def render_statechart_mermaid(current_stage: str) -> str:
    """現在段階をハイライトしたコンパクトな Mermaid stateDiagram-v2 を返す。"""
    stage = (current_stage or "collecting").strip()
    active_node = {
        "collecting": "Collecting",
        "awaiting_answers": "CrossAI_QA",
        "unanimous_auto_ready": "UnanimousAuto",
        "empirical_tiebreak": "EmpiricalTieBreak",
        "prototype_arena": "PrototypeArena",
        "chair_escalation": "ChairQueue",
    }.get(stage, "Collecting")
    return "\n".join([
        "stateDiagram-v2",
        "    [*] --> Collecting",
        "    Collecting --> CrossAI_QA: blocking質問抽出",
        "    CrossAI_QA --> Collecting: 回答回収",
        "    Collecting --> UnanimousAuto: 全員一致 & blocking 0",
        "    Collecting --> EmpiricalTieBreak: 事実・テスト対立",
        "    Collecting --> PrototypeArena: 設計対立(最大3案)",
        "    Collecting --> ChairQueue: 不可逆・好み対立",
        "    UnanimousAuto --> AutoAdopt: 自動採用(根拠必須)",
        "    EmpiricalTieBreak --> AutoAdopt: 実験証拠記録",
        "    PrototypeArena --> AutoAdopt: 実測勝案記録",
        "    ChairQueue --> AutoAdopt: 座長裁定",
        f"    note right of {active_node}: 現在地 ({stage})",
    ])
