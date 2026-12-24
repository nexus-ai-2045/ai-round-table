"""Roundtable OS v2.0 コア契約（2層評価・採否・学習カード棚・隔離 worktree 受渡し）。

既存の minutes/<slug>/journal.json を FileLock + atomic_write で原子的更新し、
採用仕様 specs/spec_vN.md と学習集約 learning_notes.md を Git 管理可能な形で生成する。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .atomicio import atomic_write
from .filelock import FileLock
from .paths import topic_dir


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_action_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def validate_opinion_v2(payload: dict[str, Any]) -> list[str]:
    """意見 JSON v2 のバリデーション。既存必須項目＋オプショナル v2 項目を検査する。"""
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["payload must be a JSON object"]

    for req in ("invocation_id", "participant", "opinion"):
        if not isinstance(payload.get(req), str) or not str(payload.get(req)).strip():
            errors.append(f"missing or empty required field: {req}")

    claims = payload.get("claims")
    if not isinstance(claims, list) or len(claims) == 0:
        errors.append("claims must be a non-empty list")

    ai_eval = payload.get("ai_eval")
    if ai_eval is not None:
        if not isinstance(ai_eval, dict):
            errors.append("ai_eval must be an object")
        else:
            if not isinstance(ai_eval.get("strengths", []), list):
                errors.append("ai_eval.strengths must be a list")
            if not isinstance(ai_eval.get("risks", []), list):
                errors.append("ai_eval.risks must be a list")
            score = ai_eval.get("score_hint")
            if score is not None:
                if not isinstance(score, (int, float)) or isinstance(score, bool) or not (1.0 <= float(score) <= 5.0):
                    errors.append("ai_eval.score_hint must be within 1.0..5.0")

    cards = payload.get("learning_cards")
    if cards is not None:
        if not isinstance(cards, list):
            errors.append("learning_cards must be a list")
        else:
            for idx, card in enumerate(cards):
                if not isinstance(card, dict):
                    errors.append(f"learning_cards[{idx}] must be an object")
                    continue
                for field_name in ("title", "why_it_matters", "explanation"):
                    val = card.get(field_name)
                    if not isinstance(val, str) or not val.strip():
                        errors.append(f"learning_cards[{idx}].{field_name} must be a non-empty string")

    return errors


def _update_journal(root: Path, slug: str, mutator) -> dict[str, Any]:
    tdir = topic_dir(root, slug)
    tdir.mkdir(parents=True, exist_ok=True)
    journal_path = tdir / "journal.json"
    lock_path = tdir / ".journal.lock"

    with FileLock(lock_path):
        if journal_path.exists():
            journal = json.loads(journal_path.read_text(encoding="utf-8"))
        else:
            journal = {"round": 1, "invocations": {}, "human_actions": []}
        if not isinstance(journal.get("human_actions"), list):
            journal["human_actions"] = []
        result = mutator(tdir, journal)
        atomic_write(journal_path, json.dumps(journal, ensure_ascii=False, indent=2) + "\n")
        return result


def adopt_spec(
    root: Path,
    slug: str,
    *,
    text: str,
    reason: str,
    response_ids: list[str] | None = None,
    rejected_alternatives: list[str] | None = None,
    constraints: list[str] | None = None,
    sqlew_sync_status: str = "pending",
) -> dict[str, Any]:
    """人間裁定を確定し、不変の specs/spec_vN.md と workspace.adopt を原子的記録する。"""
    if not text.strip() or not reason.strip():
        raise ValueError("text and reason are required for human adoption")

    def _mutate(tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        prior_adopts = [a for a in journal["human_actions"] if a.get("action") == "workspace.adopt"]
        version_num = len(prior_adopts) + 1
        spec_version = f"v{version_num}"
        action_id = _new_action_id("adopt")
        at = _now_iso()

        specs_dir = tdir / "specs"
        specs_dir.mkdir(parents=True, exist_ok=True)
        spec_path = specs_dir / f"spec_{spec_version}.md"
        rejected = rejected_alternatives or []
        cons = constraints or []
        spec_md = (
            f"# Adopted Spec {spec_version} ({slug})\n\n"
            f"- Decision ID: `{action_id}`\n"
            f"- Adopted At: `{at}`\n\n"
            f"## 採用仕様\n{text.strip()}\n\n"
            f"## 人間の採用理由\n{reason.strip()}\n\n"
            f"## 却下案\n"
            + ("\n".join(f"- {r}" for r in rejected) if rejected else "- (なし)")
            + "\n\n## 禁止・制約事項\n"
            + ("\n".join(f"- {c}" for c in cons) if cons else "- (なし)")
            + "\n"
        )
        atomic_write(spec_path, spec_md)

        record = {
            "id": action_id,
            "action": "workspace.adopt",
            "spec_version": spec_version,
            "spec_path": f"specs/spec_{spec_version}.md",
            "text": text.strip(),
            "reason": reason.strip(),
            "response_ids": list(response_ids or []),
            "rejected_alternatives": rejected,
            "constraints": cons,
            "sqlew_sync_status": sqlew_sync_status,
            "at": at,
        }
        journal["human_actions"].append(record)
        return record

    return _update_journal(root, slug, _mutate)


def record_evaluation(
    root: Path,
    slug: str,
    *,
    target_ref: str,
    verdict: str,
    satisfaction: int,
    rationale: str,
) -> dict[str, Any]:
    if verdict not in ("adopt", "adopt_with_notes", "revise", "reject"):
        raise ValueError(f"invalid verdict: {verdict}")
    if not (1 <= int(satisfaction) <= 5):
        raise ValueError("satisfaction must be 1..5")

    def _mutate(_tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        record = {
            "id": _new_action_id("eval"),
            "action": "workspace.evaluate",
            "target_ref": target_ref,
            "verdict": verdict,
            "satisfaction": int(satisfaction),
            "rationale": rationale.strip(),
            "at": _now_iso(),
        }
        journal["human_actions"].append(record)
        return record

    return _update_journal(root, slug, _mutate)


def record_learning(
    root: Path,
    slug: str,
    *,
    card_id: str,
    title: str,
    status: str,
    memo: str = "",
    source_invocation_id: str = "",
) -> dict[str, Any]:
    if status not in ("understood", "queued_for_later", "deep_dive_requested"):
        raise ValueError(f"invalid learning status: {status}")

    def _mutate(tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        at = _now_iso()
        record = {
            "id": _new_action_id("learn"),
            "action": "workspace.learn",
            "card_id": card_id,
            "title": title.strip(),
            "source_invocation_id": source_invocation_id,
            "status": status,
            "memo": memo.strip(),
            "at": at,
        }
        journal["human_actions"].append(record)

        if status == "understood":
            notes_path = tdir / "learning_notes.md"
            existing = notes_path.read_text(encoding="utf-8") if notes_path.exists() else f"# Learning Notes ({slug})\n\n"
            addition = f"## {title.strip()} (`{card_id}`)\n- 記録日時: {at}\n- メモ: {memo.strip() or '(なし)'}\n\n"
            atomic_write(notes_path, existing + addition)

        return record

    return _update_journal(root, slug, _mutate)


def prepare_worktree_handoff(
    root: Path,
    slug: str,
    *,
    target_repo: str,
    worktree_branch: str,
    provider: str,
    allowed_scope: str,
    acceptance_criteria: list[str],
) -> dict[str, Any]:
    """最新の採用版 Spec vN に紐づけて隔離 worktree 実装受渡しを記録する。"""
    def _mutate(_tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        adopts = [a for a in journal["human_actions"] if a.get("action") == "workspace.adopt"]
        if not adopts:
            raise ValueError("cannot handoff implementation before adopting a spec")
        latest = adopts[-1]
        record = {
            "id": _new_action_id("handoff"),
            "action": "workspace.handoff_impl",
            "decision_id": latest["id"],
            "spec_version": latest["spec_version"],
            "target_repo": target_repo,
            "worktree_branch": worktree_branch,
            "provider": provider,
            "allowed_scope": allowed_scope,
            "acceptance_criteria": list(acceptance_criteria),
            "at": _now_iso(),
        }
        journal["human_actions"].append(record)
        return record

    return _update_journal(root, slug, _mutate)


def record_impl_result(
    root: Path,
    slug: str,
    *,
    handoff_id: str,
    summary: str,
    evidence: str,
    commit_sha: str,
    ai_review_invocation_id: str = "",
) -> dict[str, Any]:
    """実装結果を記録し、最新 Spec 版とのズレ（stale）を正確に検知する。"""
    def _mutate(_tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        handoffs = [a for a in journal["human_actions"] if a.get("action") == "workspace.handoff_impl" and a.get("id") == handoff_id]
        if not handoffs:
            raise ValueError(f"unknown handoff_id: {handoff_id}")
        handoff = handoffs[-1]
        adopts = [a for a in journal["human_actions"] if a.get("action") == "workspace.adopt"]
        latest_spec = adopts[-1]["spec_version"] if adopts else handoff["spec_version"]
        is_stale = handoff["spec_version"] != latest_spec

        record = {
            "id": _new_action_id("result"),
            "action": "workspace.result",
            "decision_id": handoff["decision_id"],
            "handoff_id": handoff_id,
            "implemented_spec_version": handoff["spec_version"],
            "latest_spec_version": latest_spec,
            "stale": is_stale,
            "summary": summary.strip(),
            "evidence": evidence.strip(),
            "commit_sha": commit_sha.strip(),
            "ai_review_invocation_id": ai_review_invocation_id,
            "at": _now_iso(),
        }
        journal["human_actions"].append(record)
        return record

    return _update_journal(root, slug, _mutate)


def summarize_topic_os_state(root: Path, slug: str) -> dict[str, Any]:
    """UI・ブリッジ向けに最新採用版・後で学ぶ棚件数・stale 件数を導出する。"""
    tdir = topic_dir(root, slug)
    journal_path = tdir / "journal.json"
    if not journal_path.exists():
        return {"latest_spec_version": None, "queued_learning_count": 0, "stale_results_count": 0}
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    actions = journal.get("human_actions") or []
    adopts = [a for a in actions if a.get("action") == "workspace.adopt"]
    latest_spec = adopts[-1]["spec_version"] if adopts else None

    learn_latest: dict[str, str] = {}
    for a in actions:
        if a.get("action") == "workspace.learn" and a.get("card_id"):
            learn_latest[str(a["card_id"])] = str(a.get("status"))
    queued_learning = sum(1 for st in learn_latest.values() if st == "queued_for_later")

    stale_count = sum(
        1 for a in actions
        if a.get("action") == "workspace.result"
        and latest_spec is not None
        and a.get("implemented_spec_version") != latest_spec
    )
    return {
        "latest_spec_version": latest_spec,
        "queued_learning_count": queued_learning,
        "stale_results_count": stale_count,
    }
