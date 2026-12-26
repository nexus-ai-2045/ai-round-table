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

from . import ledger
from .atomicio import atomic_write
from .filelock import FileLock
from .paths import topic_dir, validate_slug


def _is_managed_git_root(root: Path) -> bool:
    return ledger.work_tree_root(root) == root.resolve()


def _normalize_repo_specs(root: Path, repos: list[Any] | None) -> tuple[list[str], list[dict[str, Any]]]:
    """str または {name, path} の配列を正規化する（後方互換）。"""
    raw_items = repos if repos is not None else [root.name]
    names: list[str] = []
    specs: list[dict[str, Any]] = []
    for item in raw_items:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            raw_path = item.get("path")
            path_str = str(raw_path).strip() if isinstance(raw_path, str) and raw_path.strip() else None
            if not name and path_str:
                name = Path(path_str).name
            if not name:
                continue
            names.append(name)
            specs.append({"name": name, "path": path_str})
        else:
            name = str(item or "").strip()
            if not name:
                continue
            names.append(name)
            specs.append({"name": name, "path": None})
    if not names:
        names = [root.name]
        specs = [{"name": root.name, "path": None}]
    return names, specs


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


def _topic_lock_path(root: Path, slug: str, name: str) -> Path:
    """既存 TopicPaths.lock と同一の <root>/.locks/<slug>/<name>.lock を返す。"""
    clean = validate_slug(slug)
    return root / ".locks" / clean / f"{name}.lock"


def _update_journal(
    root: Path,
    slug: str,
    mutator,
    *,
    commit_message: str = "roundtable-os: update journal",
) -> Any:
    clean = validate_slug(slug)
    tdir = topic_dir(root, clean)
    tdir.mkdir(parents=True, exist_ok=True)
    journal_path = tdir / "journal.json"
    lock_path = _topic_lock_path(root, clean, "journal.json")

    with FileLock(lock_path):
        managed = _is_managed_git_root(root)
        if managed and journal_path.exists():
            ledger.require_clean(root, [journal_path])
        if journal_path.exists():
            journal = json.loads(journal_path.read_text(encoding="utf-8"))
        else:
            journal = {"round": 1, "invocations": {}, "human_actions": []}
        if not isinstance(journal.get("human_actions"), list):
            journal["human_actions"] = []
        raw_out = mutator(tdir, journal)
        extra_paths: list[Path] = []
        if isinstance(raw_out, tuple) and len(raw_out) == 2 and isinstance(raw_out[1], list):
            result, extra_paths = raw_out
        else:
            result = raw_out
        atomic_write(journal_path, json.dumps(journal, ensure_ascii=False, indent=2) + "\n")
        if managed:
            commit_targets = [journal_path, *[p for p in extra_paths if p.exists()]]
            ledger.commit(root, commit_targets, commit_message)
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
    decided_by_type: str = "human",
    decided_by_id: str = "chair",
    decision_kind: str = "spec_adopt",
) -> dict[str, Any]:
    """裁定を確定し、不変の specs/spec_vN.md と workspace.adopt を原子的記録する。"""
    if not text.strip() or not reason.strip():
        raise ValueError("text and reason are required for human adoption")
    clean_by_type = (decided_by_type or "human").strip().lower()
    if clean_by_type not in ("human", "ai", "system"):
        raise ValueError(f"invalid decided_by_type: {decided_by_type!r}")
    clean_by_id = (decided_by_id or "chair").strip() or "chair"
    clean_dec_kind = (decision_kind or "spec_adopt").strip().lower() or "spec_adopt"

    def _mutate(tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        prior_nums: list[int] = []
        for a in journal["human_actions"]:
            if a.get("action") == "workspace.adopt":
                ver = str(a.get("spec_version") or "")
                if ver.startswith("v") and ver[1:].isdigit():
                    prior_nums.append(int(ver[1:]))
        version_num = (max(prior_nums) + 1) if prior_nums else 1
        spec_version = f"v{version_num}"
        action_id = _new_action_id("adopt")
        at = _now_iso()

        specs_dir = tdir / "specs"
        specs_dir.mkdir(parents=True, exist_ok=True)
        spec_path = specs_dir / f"spec_{spec_version}.md"
        if spec_path.exists():
            raise ValueError(f"spec file already exists: {spec_path.name}")
        rejected = rejected_alternatives or []
        cons = constraints or []
        spec_md = (
            f"# Adopted Spec {spec_version} ({slug})\n\n"
            f"- Decision ID: `{action_id}`\n"
            f"- Decided By: `{clean_by_type}:{clean_by_id}` (`{clean_dec_kind}`)\n"
            f"- Adopted At: `{at}`\n\n"
            f"## 採用仕様\n{text.strip()}\n\n"
            f"## 採用理由\n{reason.strip()}\n\n"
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
            "decided_by_type": clean_by_type,
            "decided_by_id": clean_by_id,
            "decision_kind": clean_dec_kind,
            "at": at,
        }
        journal["human_actions"].append(record)
        return record, [spec_path]

    return _update_journal(root, slug, _mutate, commit_message=f"roundtable-os: adopt spec ({slug})")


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

    return _update_journal(root, slug, _mutate, commit_message=f"roundtable-os: evaluate ({slug})")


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
    clean_card_id = card_id.strip()
    if not clean_card_id:
        raise ValueError("card_id is required")
    if status not in ("understood", "queued_for_later", "deep_dive_requested"):
        raise ValueError(f"invalid learning status: {status}")

    def _mutate(tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        at = _now_iso()
        record = {
            "id": _new_action_id("learn"),
            "action": "workspace.learn",
            "card_id": clean_card_id,
            "title": title.strip(),
            "source_invocation_id": source_invocation_id,
            "status": status,
            "memo": memo.strip(),
            "at": at,
        }
        journal["human_actions"].append(record)

        extra: list[Path] = []
        if status == "understood":
            notes_path = tdir / "learning_notes.md"
            existing = notes_path.read_text(encoding="utf-8") if notes_path.exists() else f"# Learning Notes ({slug})\n\n"
            marker = f"(`{clean_card_id}`)"
            if marker not in existing:
                addition = f"## {title.strip()} {marker}\n- 記録日時: {at}\n- メモ: {memo.strip() or '(なし)'}\n\n"
                atomic_write(notes_path, existing + addition)
                extra.append(notes_path)

        return record, extra

    return _update_journal(root, slug, _mutate, commit_message=f"roundtable-os: learning ({slug})")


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


def create_topic_workspace(
    root: Path,
    *,
    slug: str,
    title: str,
    repos: list[Any] | None = None,
    providers: list[str] | None = None,
) -> dict[str, Any]:
    """外部 Git ROOT に新規議題ディレクトリと初期 SSOT ファイルを原子的作成・commit する。"""
    clean_slug = validate_slug(slug.strip())
    clean_title = title.strip() or clean_slug
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    ledger.ensure_git_root(root)

    tdir = topic_dir(root, clean_slug)
    if (tdir / "journal.json").exists():
        raise ValueError(f"topic already exists: {clean_slug}")

    (tdir / "scratch").mkdir(parents=True, exist_ok=True)
    (tdir / "snapshot").mkdir(parents=True, exist_ok=True)
    seat_providers = [p.strip() for p in (providers or ["antigravity", "claude", "codex", "grok"]) if str(p).strip()]
    if not seat_providers:
        raise ValueError("providers must not be empty")
    repo_list, repo_specs = _normalize_repo_specs(root, repos)

    seats_data = {
        f"rt/{clean_slug}/{p}": {
            "participant": p,
            "title": f"{p} 席 ({clean_title})",
            "transport": "manual-tier3",
            "repos": repo_list,
        }
        for p in seat_providers
    }
    journal_data = {
        "round": 1,
        "title": clean_title,
        "repos": repo_list,
        "repo_specs": repo_specs,
        "invocations": {},
        "human_actions": [],
    }
    minutes_md = (
        f"# {clean_title}\n\n"
        f"- Slug: `{clean_slug}`\n"
        f"- Repos: {', '.join(repo_list)}\n"
        f"- Created At: `{_now_iso()}`\n"
    )
    seats_path = tdir / "seats.json"
    journal_path = tdir / "journal.json"
    minutes_path = tdir / "minutes.md"
    atomic_write(seats_path, json.dumps(seats_data, ensure_ascii=False, indent=2) + "\n")
    atomic_write(journal_path, json.dumps(journal_data, ensure_ascii=False, indent=2) + "\n")
    atomic_write(minutes_path, minutes_md)
    ledger.commit(root, [seats_path, journal_path, minutes_path], f"roundtable-os: create topic {clean_slug}")
    return {
        "slug": clean_slug,
        "title": clean_title,
        "repos": repo_list,
        "repo_specs": repo_specs,
        "providers": seat_providers,
    }


def bind_seat_session(
    root: Path,
    slug: str,
    *,
    seat_id: str | None = None,
    provider: str | None = None,
    thread_ref: str,
    window_hint: str | None = None,
    display_title: str | None = None,
) -> dict[str, Any]:
    """seats.json に既存ローカルセッションID (thread_ref) を安全に紐付け・commit する。"""
    clean_slug = validate_slug(slug)
    clean_ref = thread_ref.strip()
    if not clean_ref:
        raise ValueError("thread_ref is required")
    tdir = topic_dir(root, clean_slug)
    seats_path = tdir / "seats.json"
    lock_path = _topic_lock_path(root, clean_slug, "seats.json")

    with FileLock(lock_path):
        managed = _is_managed_git_root(root)
        if managed and seats_path.exists():
            ledger.require_clean(root, [seats_path])
        seats: dict[str, Any] = {}
        if seats_path.exists():
            loaded = json.loads(seats_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("seats.json must be a JSON object")
            seats = loaded

        target_key: str | None = None
        if seat_id and seat_id in seats and isinstance(seats[seat_id], dict):
            target_key = seat_id
        elif provider:
            norm_prov = provider.strip().lower()
            for k, v in seats.items():
                if isinstance(v, dict) and str(v.get("participant") or "").strip().lower() == norm_prov:
                    target_key = k
                    break
            if target_key is None:
                target_key = f"rt/{clean_slug}/{norm_prov}"
                seats[target_key] = {
                    "participant": norm_prov,
                    "title": display_title or f"{norm_prov} 席",
                    "transport": "manual-tier3",
                }
        if target_key is None:
            raise ValueError("matching seat not found; specify valid seat_id or provider")

        entry = dict(seats[target_key])
        entry["thread_ref"] = clean_ref
        if window_hint and window_hint.strip():
            entry["window_hint"] = window_hint.strip()
        if display_title and display_title.strip():
            entry["display_title"] = display_title.strip()
        seats[target_key] = entry
        tdir.mkdir(parents=True, exist_ok=True)
        atomic_write(seats_path, json.dumps(seats, ensure_ascii=False, indent=2) + "\n")
        if managed:
            ledger.commit(root, [seats_path], f"roundtable-os: bind seat {target_key}")
        return {"seat_id": target_key, "seat": entry}


def build_relay_packets(
    root: Path,
    slug: str,
    *,
    focus_prompt: str,
    target_providers: list[str],
    quoted_opinions: list[dict[str, str]] | None = None,
    open_questions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """前回回答の引用と論点フォーカス・未回答名指し質問を束ねて次ラウンド（引用リレー）を記録・生成する。"""
    if not focus_prompt.strip():
        raise ValueError("focus_prompt is required")
    if not target_providers:
        raise ValueError("target_providers must not be empty")

    quotes = quoted_opinions or []
    for idx, q in enumerate(quotes):
        if not isinstance(q, dict):
            raise ValueError(f"quoted_opinions[{idx}] must be an object")
    quote_block = "\n".join(
        f"> [{q.get('provider', 'seat')}] {str(q.get('summary') or '').strip()}"
        for q in quotes
        if str(q.get("summary") or "").strip()
    )
    pending_qs = [q for q in (open_questions or []) if isinstance(q, dict) and str(q.get("status") or "open") == "open"]

    def _mutate(tdir: Path, journal: dict[str, Any]) -> dict[str, Any]:
        next_round = int(journal.get("round") or 1) + 1
        journal["round"] = next_round
        action_id = _new_action_id("relay")
        at = _now_iso()

        packets = []
        for prov in target_providers:
            prov_key = (prov or "").strip().lower()
            seat_qs = [
                q for q in pending_qs
                if str(q.get("toActorId") or q.get("to_actor_id") or "").strip().lower() == prov_key
            ]
            qa_block = ""
            if seat_qs:
                lines = ["\n## 名指し質問（要回答）"]
                for q in seat_qs:
                    blk = "[BLOCKING] " if q.get("blocking") else ""
                    from_id = str(q.get("fromActorId") or q.get("from_actor_id") or "other")
                    qtxt = str(q.get("questionText") or q.get("question_text") or "").strip()
                    lines.append(f"- {blk}({from_id} → @{prov_key}): {qtxt}")
                qa_block = "\n".join(lines) + "\n"
            instruction = (
                f"[Round {next_round} 引用リレー / {prov}]\n"
                f"以下の他席の要点を踏まえ、相違点・リスク・改善案に絞って回答してください。\n"
                + (f"\n{quote_block}\n" if quote_block else "")
                + qa_block
                + f"\n## 座長からの追加論点\n{focus_prompt.strip()}\n"
            )
            packets.append({"provider": prov, "round": next_round, "instruction": instruction, "questionCount": len(seat_qs)})

        record = {
            "id": action_id,
            "action": "workspace.relay_round",
            "round": next_round,
            "focus_prompt": focus_prompt.strip(),
            "target_providers": list(target_providers),
            "quoted_count": len(quotes),
            "at": at,
        }
        journal["human_actions"].append(record)

        relay_path = tdir / "scratch" / f"relay_round_{next_round}.json"
        relay_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(relay_path, json.dumps({"round": next_round, "packets": packets}, ensure_ascii=False, indent=2) + "\n")
        return {"round": next_round, "action": record, "packets": packets}

    return _update_journal(root, slug, _mutate, commit_message=f"roundtable-os: relay round ({slug})")
