"""Roundtable Deck (Swift GUI) 向けの常駐ローカル HTTP ブリッジ。

標準ライブラリのみで 127.0.0.1 に待受けし、毎回の CLI 起動オーバーヘッドを
なくして 1〜5ms で議事録 SSOT の投影・neku_mode ディスパッチ・人間裁定・
学習カード棚・隔離 worktree 受渡し・残量/アダプタ観測を提供する。
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .ai_profiles import list_profiles
from .atomicio import atomic_write
from .consensus import (
    evaluate_round_consensus,
    extract_structured_signals,
    rank_prototype_benchmarks,
    render_statechart_mermaid,
)
from .filelock import FileLock, LockTimeout
from .ledger import LedgerError
from .mcp_bridge import NexusMemoryGraphBridge, SqlewSyncBridge
from .memory_db import (
    add_prototype_benchmark,
    adopt_decision_id,
    answer_targeted_question,
    ask_targeted_question,
    consolidate_memory,
    get_idea,
    get_topic_memory_bundle,
    list_targeted_questions,
    open_conflict,
    promote_idea,
    record_decision,
    record_improvement_idea,
    resolve_conflict,
    search_memory,
    sync_topic_to_memory,
)
from .neku_mode import build_role_packets, check_ael_spec, check_multi_repo_ael
from .paths import topic_dir, validate_slug
from .read_model import export_topic
from .roundtable_os import (
    _update_journal,
    adopt_spec,
    bind_seat_session,
    build_relay_packets,
    create_topic_workspace,
    prepare_worktree_handoff,
    record_impl_result,
    record_learning,
    summarize_topic_os_state,
)
from .seat_adapters import AdapterRegistry
from .session_collector import (
    collect_topic_responses,
    compute_comparison_notes,
    discover_local_sessions,
    latest_request,
    make_tldr,
    request_line,
)

_PROVIDER_LABELS = {
    "antigravity": ("Antigravity", "司令塔・統合"),
    "claude": ("Claude", "構造設計"),
    "codex": ("Codex", "並列実装"),
    "cursor": ("Cursor", "UI・リファクタ"),
    "grok": ("Grok Bot", "逆張りレビュー"),
    "chatgpt": ("ChatGPT", "UX・別案"),
    "devin": ("Devin", "自律実装"),
    "muse": ("Muse", "発想構成"),
    "hermes": ("Hermes", "高速連携"),
    "q": ("Q", "クラウドCLI"),
}


def _build_suggested_spec_draft(threads: list[dict[str, Any]], slug: str) -> tuple[str, str]:
    collected = [t for t in threads if t.get("hasCollectedAnswer")]
    if not collected:
        return "", ""
    lines: list[str] = []
    actors: list[str] = []
    for t in collected:
        prov = str(t.get("provider") or "seat")
        actors.append(prov)
        head = str(t.get("tldr") or "").strip() or str(t.get("summary") or "").strip()
        if head:
            lines.append(f"- [{prov}] {head}")
    if not lines:
        return "", ""
    draft = f"## 統合採用案 ({slug})\n" + "\n".join(lines)
    reason = f"{', '.join(actors)} の回答要点を統合採用（座長確認のうえ調整可）"
    return draft, reason


def _build_handoff_prompt(slug: str, rec: dict[str, Any], spec_md: str) -> str:
    provider = str(rec.get("provider") or "codex")
    repo = str(rec.get("target_repo") or "")
    branch = str(rec.get("worktree_branch") or f"feat/{slug}")
    scope = str(rec.get("allowed_scope") or "**")
    ver = str(rec.get("spec_version") or "v1")
    hid = str(rec.get("id") or "")
    criteria = [str(c) for c in (rec.get("acceptance_criteria") or []) if str(c).strip()]
    crit_block = "\n".join(f"- {c}" for c in criteria) if criteria else "- pytest / 既存チェック通過"
    spec_excerpt = spec_md.strip()[:2500] if spec_md.strip() else "（採用 Spec ファイルを参照）"
    return (
        f"# 実装依頼 ({slug} / Spec {ver})\n\n"
        f"- 担当: `{provider}`\n"
        f"- 対象リポ: `{repo}`\n"
        f"- 隔離ブランチ: `{branch}`\n"
        f"- 変更許可範囲: `{scope}`\n"
        f"- Handoff ID: `{hid}`\n\n"
        f"## 採用仕様（抜粋）\n{spec_excerpt}\n\n"
        f"## 完了条件\n{crit_block}\n\n"
        f"## 完了後の返却事項\n"
        f"1. 変更要約（1〜3行）\n"
        f"2. テスト/検証コマンドと結果\n"
        f"3. commit SHA または PR URL\n"
        f"→ Roundtable Deck「受渡・学習」タブの「実装結果を円卓へ戻す」へ貼付して記録してください。\n"
    )


_AEL_CACHE_LOCK = threading.Lock()
_AEL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_AEL_REFRESHING: set[str] = set()
_AEL_CACHE_TTL_S = 60.0
_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_EXCLUDED_DISPATCH_PROVIDERS = frozenset({"chrome"})


def _parse_finite_float(
    payload: dict[str, Any],
    key: str,
    *,
    default: float | None = None,
    required: bool = False,
) -> float | None:
    if key not in payload or payload[key] is None:
        if required:
            raise ValueError(f"{key} is required")
        return default
    raw = payload[key]
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ValueError(f"{key} must be a finite number")
    if isinstance(raw, str) and not raw.strip():
        raise ValueError(f"{key} must be a finite number")
    try:
        num = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a finite number") from exc
    if not math.isfinite(num):
        raise ValueError(f"{key} must be finite (NaN/Inf not allowed)")
    return num


def _parse_strict_int(
    payload: dict[str, Any],
    key: str,
    *,
    default: int | None = None,
    required: bool = False,
) -> int | None:
    if key not in payload or payload[key] is None:
        if required:
            raise ValueError(f"{key} is required")
        return default
    raw = payload[key]
    if isinstance(raw, bool) or isinstance(raw, float) or not isinstance(raw, (int, str)):
        raise ValueError(f"{key} must be an integer")
    if isinstance(raw, str):
        s = raw.strip()
        if not s or (s.startswith("-") and not s[1:].isdigit()) or (not s.startswith("-") and not s.isdigit()):
            raise ValueError(f"{key} must be an integer")
        return int(s)
    return int(raw)


def _extract_hostname(host_header: str) -> str:
    raw = (host_header or "").strip()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end].lower() if end != -1 else raw.lower()
    return raw.split(":", 1)[0].lower()


def _normalize_single_ael_result(res: dict[str, Any]) -> dict[str, Any]:
    if res.get("status") == "passed" and res.get("dirty"):
        return {**res, "status": "passed_dirty"}
    return res


def _get_cached_ael_status(root: Path) -> dict[str, Any]:
    """/api/state をブロックしないよう .ael/ 未構成は即返却し、更新中も直前の有効値を維持する。"""
    if not (root / ".ael").exists():
        return {"status": "not_configured", "detail": ".ael/ 未構成", "repos": []}
    key = str(root.resolve())
    now = time.monotonic()
    with _AEL_CACHE_LOCK:
        cached = _AEL_CACHE.get(key)
        if cached and (now - cached[0]) < _AEL_CACHE_TTL_S:
            return cached[1]
        if key in _AEL_REFRESHING:
            return cached[1] if cached else {"status": "checking", "detail": "非同期検査中", "repos": []}
        _AEL_REFRESHING.add(key)

    def _runner() -> None:
        try:
            raw = check_ael_spec(root)
            res = _normalize_single_ael_result(raw)
        except Exception as exc:  # pragma: no cover - defensive guard
            res = {"status": "error", "detail": str(exc)}
        with _AEL_CACHE_LOCK:
            _AEL_CACHE[key] = (time.monotonic(), res)
            _AEL_REFRESHING.discard(key)

    threading.Thread(target=_runner, daemon=True).start()
    return cached[1] if cached else {"status": "checking", "detail": "非同期検査中", "repos": []}


def _get_cached_multi_ael_status(root: Path, repo_specs: list[dict[str, Any]]) -> dict[str, Any]:
    """対象リポ群の .ael/ を非同期 TTL キャッシュ付きで並列検査する。

    混在構成（path あり＋path=None）でも全件を check_multi_repo_ael に渡し、
    未設定リポを落とさず厳格に incomplete を返す。
    """
    has_any_path = any(
        isinstance(s.get("path"), str) and s["path"].strip()
        for s in repo_specs
    )
    if not has_any_path:
        return _get_cached_ael_status(root)
    cache_key = "multi:" + json.dumps(
        sorted((str(s.get("name") or ""), str(s.get("path") or "")) for s in repo_specs),
        ensure_ascii=False,
    )
    now = time.monotonic()
    with _AEL_CACHE_LOCK:
        cached = _AEL_CACHE.get(cache_key)
        if cached and (now - cached[0]) < _AEL_CACHE_TTL_S:
            return cached[1]
        if cache_key in _AEL_REFRESHING:
            return cached[1] if cached else {"status": "checking", "detail": "非同期検査中", "repos": []}
        _AEL_REFRESHING.add(cache_key)

    def _runner() -> None:
        try:
            res = check_multi_repo_ael(repo_specs)
        except Exception as exc:  # pragma: no cover - defensive guard
            res = {"status": "error", "detail": str(exc), "repos": []}
        with _AEL_CACHE_LOCK:
            _AEL_CACHE[cache_key] = (time.monotonic(), res)
            _AEL_REFRESHING.discard(cache_key)

    threading.Thread(target=_runner, daemon=True).start()
    return cached[1] if cached else {"status": "checking", "detail": "非同期検査中", "repos": []}


def _read_collected_opinions(tdir: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    path = tdir / "scratch" / "collected_opinions.json"
    if not path.exists():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, []
    if not isinstance(data, dict):
        return {}, []
    by_seat: dict[str, dict[str, Any]] = {}
    for item in data.get("collected") or []:
        if isinstance(item, dict):
            sid = str(item.get("seatId") or "").strip()
            if sid:
                by_seat[sid] = item
    diffs = [str(d) for d in (data.get("differences") or []) if str(d).strip()]
    # 回収した後に新しい依頼があれば、前の依頼への回答は今の回答に数えない
    try:
        invocations = json.loads((tdir / "journal.json").read_text(encoding="utf-8")).get("invocations")
    except (OSError, ValueError, AttributeError):
        invocations = None
    current: dict[str, dict[str, Any]] = {}
    for sid, item in by_seat.items():
        request = latest_request(invocations, str(item.get("provider") or ""))
        request_id, sent = request or (None, False)
        linked = item.get("requestId")
        if linked == request_id or (linked is None and not sent):
            current[sid] = item
    if len(current) != len(by_seat):
        diffs = compute_comparison_notes(list(current.values()))
    return current, diffs


def _map_state(raw_state: str) -> str:
    if raw_state in ("prepared", "delivered"):
        return "running"
    if raw_state in ("delivery-unknown", "output-received"):
        return "waitingHuman"
    if raw_state in ("validated", "merged"):
        return "done"
    if raw_state == "failed":
        return "error"
    return "idle"


def build_deck_state(
    root: Path,
    active_slug: str | None = None,
    registry: AdapterRegistry | None = None,
) -> dict[str, Any]:
    """外部 Git ROOT の minutes/ を走査して Swift DeckState 互換の辞書を返す。"""
    reg = registry or AdapterRegistry()
    minutes_root = root / "minutes"
    sessions: list[dict[str, Any]] = []

    if minutes_root.is_dir():
        slugs = sorted(p.name for p in minutes_root.iterdir() if p.is_dir())
        for slug in slugs:
            exported = export_topic(root, slug)
            if exported.get("status") != "available":
                continue

            os_summary = summarize_topic_os_state(root, slug)
            tdir = root / "minutes" / slug
            journal_meta: dict[str, Any] = {}
            try:
                jp = tdir / "journal.json"
                if jp.exists():
                    loaded_j = json.loads(jp.read_text(encoding="utf-8"))
                    if isinstance(loaded_j, dict):
                        journal_meta = loaded_j
            except (OSError, ValueError):
                journal_meta = {}

            raw_seats_meta: dict[str, dict[str, Any]] = {}
            try:
                sp = tdir / "seats.json"
                if sp.exists():
                    loaded_s = json.loads(sp.read_text(encoding="utf-8"))
                    if isinstance(loaded_s, dict):
                        raw_seats_meta = {
                            str(k): v for k, v in loaded_s.items() if isinstance(v, dict)
                        }
            except (OSError, ValueError):
                raw_seats_meta = {}

            raw_repos = journal_meta.get("repos")
            parsed_repos = (
                [str(r).strip() for r in raw_repos if str(r).strip()]
                if isinstance(raw_repos, list)
                else []
            )
            topic_repos = parsed_repos if parsed_repos else [root.name]
            raw_specs = journal_meta.get("repo_specs")
            topic_repo_specs = (
                [s for s in raw_specs if isinstance(s, dict)]
                if isinstance(raw_specs, list)
                else [{"name": r, "path": None} for r in topic_repos]
            )
            topic_title = str(journal_meta.get("title") or slug).strip() or slug

            collected_by_seat, comparison_notes = _read_collected_opinions(tdir)
            threads: list[dict[str, Any]] = []
            inv_by_participant: dict[str, list[dict[str, Any]]] = {}
            for inv in exported.get("invocations", []):
                part = str(inv.get("participant") or "other")
                inv_by_participant.setdefault(part, []).append(inv)

            for seat in exported.get("seats", []):
                part = str(seat.get("participant") or "").strip().lower()
                raw_prov = str(seat.get("provider") or "").strip().lower()
                if part in _PROVIDER_LABELS:
                    provider = part
                elif raw_prov in _PROVIDER_LABELS:
                    provider = raw_prov
                else:
                    provider = "claude"
                part_key = str(seat.get("participant") or provider)
                seat_id = str(seat.get("id") or f"{slug}-{part_key}")
                raw_seat = raw_seats_meta.get(seat_id, {})
                invs = inv_by_participant.get(part_key, [])
                latest_state = str(invs[-1].get("state")) if invs else "idle"
                collected_item = collected_by_seat.get(seat_id)
                has_collected = collected_item is not None
                mapped = _map_state(latest_state)
                if mapped == "idle" and has_collected:
                    mapped = "done"
                _, default_role = _PROVIDER_LABELS[provider]
                if collected_item:
                    display_summary = str(collected_item.get("summary") or "")
                    display_tldr = str(collected_item.get("tldr") or "").strip() or make_tldr(
                        str(collected_item.get("rawExcerpt") or display_summary)
                    )
                    key_points = [str(kp) for kp in (collected_item.get("keyPoints") or [])[:3]]
                    answer_updated_at = collected_item.get("updatedAt")
                else:
                    display_summary = (
                        f"状態: {latest_state}" if latest_state != "idle" else "未回収（セッション紐付け後に収集）"
                    )
                    display_tldr = ""
                    key_points = []
                    answer_updated_at = None
                threads.append({
                    "id": seat_id,
                    "provider": provider,
                    "role": default_role,
                    "title": str(seat.get("title") or part_key),
                    "repoName": topic_repos[0],
                    "status": mapped,
                    "updatedAgo": f"R{exported['topic'].get('round') or 1}",
                    "isSubthread": False,
                    "tldr": display_tldr,
                    "summary": display_summary,
                    "keyPoints": key_points,
                    "hasCollectedAnswer": has_collected,
                    "answerUpdatedAt": answer_updated_at,
                    "windowHint": raw_seat.get("window_hint") or seat.get("title") or topic_repos[0],
                    "threadRef": seat.get("conversation_id") or raw_seat.get("thread_ref"),
                })

            has_unknown = any(t["status"] == "waitingHuman" for t in threads)
            done_count = sum(1 for t in threads if t["status"] == "done")
            collected_count = sum(1 for t in threads if t["hasCollectedAnswer"])
            unlinked_count = sum(1 for item in collected_by_seat.values() if not item.get("requestId"))
            ready_count = max(done_count, collected_count)
            running_count = sum(1 for t in threads if t["status"] == "running")
            stale_count = os_summary["stale_results_count"]
            spec_tag = f" ({os_summary['latest_spec_version']})" if os_summary["latest_spec_version"] else ""
            delivery_gate_reason = (
                "送達不明または確認待ちの席があります。自動再送は停止中です。内容を確認・照合してください。"
                if has_unknown else None
            )
            adopt_gate_ready = ready_count >= 1
            adopt_gate_summary = (
                f"{collected_count}席の回答を回収済み。案を比較・採用して Spec を確定できます。"
                + (f"（うち{unlinked_count}席は依頼との対応は未確認）" if unlinked_count else "")
                if collected_count >= 1
                else (
                    f"{done_count}席の回答が確定済みです。案を比較・採用して Spec を確定できます。"
                    if done_count >= 1 else None
                )
            )
            phase_label = (
                f"版ズレ検知 {stale_count}件" if stale_count > 0
                else "送達確認待ち" if has_unknown
                else f"{running_count}席 稼働中{spec_tag}" if running_count > 0
                else f"採用判断可能{spec_tag}" if adopt_gate_ready
                else f"合議待機中{spec_tag}"
            )

            suggested_spec, suggested_reason = _build_suggested_spec_draft(threads, slug)
            sessions.append({
                "id": f"sess-{slug}",
                "slug": slug,
                "title": topic_title,
                "repos": topic_repos,
                "repoSpecs": topic_repo_specs,
                "mode": "設計",
                "phaseLabel": phase_label,
                "gateReason": delivery_gate_reason,
                "deliveryGateReason": delivery_gate_reason,
                "adoptGateReady": adopt_gate_ready,
                "adoptGateSummary": adopt_gate_summary,
                "suggestedSpecDraft": suggested_spec,
                "suggestedReasonDraft": suggested_reason,
                "comparisonNotes": comparison_notes,
                "collectedCount": collected_count,
                "latestSpecVersion": os_summary["latest_spec_version"],
                "threads": threads,
            })

    chosen_session = (
        next((s for s in sessions if s["slug"] == active_slug), None)
        if active_slug else None
    ) or (sessions[0] if sessions else None)
    chosen_id = chosen_session["id"] if chosen_session else ""
    ael_info = _get_cached_multi_ael_status(
        root,
        chosen_session.get("repoSpecs", []) if chosen_session else [],
    )
    ael_label = f"AEL: {ael_info['status']}"

    return {
        "selectedProviderFilter": None,
        "selectedRepoFilter": "すべてのリポジトリ",
        "activeSessionId": chosen_id,
        "sessions": sessions,
        "usages": reg.list_usage(),
        "usageExpanded": False,
        "bridgeConnected": True,
        "magnetStatusText": "右スナップ待機中",
        "aelStatusLabel": ael_label,
        "aelRepoResults": ael_info.get("repos") or [],
    }


def build_topic_detail(root: Path, slug: str) -> dict[str, Any]:
    """折りたたみ詳細ドロワー向けに最新 Spec 本文・受渡履歴・学習カード棚を返す。"""
    clean_slug = validate_slug(slug)
    tdir = topic_dir(root, clean_slug)
    journal_path = tdir / "journal.json"
    if not journal_path.exists():
        raise ValueError(f"unknown topic: {clean_slug}")
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    actions = journal.get("human_actions") or []
    adopts = [a for a in actions if a.get("action") == "workspace.adopt"]
    latest_spec_ver = str(adopts[-1].get("spec_version")) if adopts else None
    latest_spec_md = ""
    if latest_spec_ver:
        spec_path = tdir / "specs" / f"spec_{latest_spec_ver}.md"
        if spec_path.is_file():
            latest_spec_md = spec_path.read_text(encoding="utf-8")[:12000]

    handoffs = [
        {
            "id": str(a.get("id") or ""),
            "specVersion": str(a.get("spec_version") or ""),
            "targetRepo": str(a.get("target_repo") or ""),
            "worktreeBranch": str(a.get("worktree_branch") or ""),
            "provider": str(a.get("provider") or ""),
            "allowedScope": str(a.get("allowed_scope") or "**"),
            "stale": bool(latest_spec_ver and a.get("spec_version") != latest_spec_ver),
            "at": str(a.get("at") or ""),
        }
        for a in actions
        if a.get("action") == "workspace.handoff_impl"
    ]
    impl_results = [
        {
            "id": str(a.get("id") or ""),
            "handoffId": str(a.get("handoff_id") or ""),
            "implementedSpecVersion": str(a.get("implemented_spec_version") or ""),
            "latestSpecVersion": str(a.get("latest_spec_version") or ""),
            "stale": bool(latest_spec_ver and a.get("implemented_spec_version") != latest_spec_ver),
            "summary": str(a.get("summary") or ""),
            "evidence": str(a.get("evidence") or ""),
            "commitSha": str(a.get("commit_sha") or ""),
            "at": str(a.get("at") or ""),
        }
        for a in actions
        if a.get("action") == "workspace.result"
    ]
    learn_by_card: dict[str, dict[str, Any]] = {}
    for a in actions:
        if a.get("action") == "workspace.learn" and a.get("card_id"):
            cid = str(a["card_id"])
            learn_by_card[cid] = {
                "cardId": cid,
                "title": str(a.get("title") or cid),
                "status": str(a.get("status") or ""),
                "memo": str(a.get("memo") or ""),
                "at": str(a.get("at") or ""),
            }
    summary = summarize_topic_os_state(root, clean_slug)
    try:
        sync_topic_to_memory(root, clean_slug)
    except Exception:
        pass
    mem_bundle = get_topic_memory_bundle(root, clean_slug)
    by_seat, _diffs = _read_collected_opinions(tdir)
    open_blocking_q = sum(
        1 for q in mem_bundle["questions"]
        if q.get("status") == "open" and q.get("blocking")
    )
    consensus_info = evaluate_round_consensus(
        list(by_seat.values()),
        open_blocking_questions=open_blocking_q,
    )
    return {
        "ok": True,
        "slug": clean_slug,
        "latestSpecVersion": latest_spec_ver,
        "latestSpecMarkdown": latest_spec_md,
        "handoffs": list(reversed(handoffs)),
        "implResults": list(reversed(impl_results)),
        "learningCards": list(learn_by_card.values()),
        "staleCount": summary["stale_results_count"],
        "memory": mem_bundle,
        "consensus": consensus_info,
        "aiProfiles": list_profiles(),
        "statechartMermaid": render_statechart_mermaid(consensus_info["stage"]),
    }


def _seat_thread_refs(root: Path, slug: str) -> dict[str, str]:
    try:
        seats = json.loads((topic_dir(root, slug) / "seats.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    refs: dict[str, str] = {}
    for seat in seats.values() if isinstance(seats, dict) else ():
        if not isinstance(seat, dict):
            continue
        part = str(seat.get("participant") or "").strip().lower()
        ref = seat.get("thread_ref") or seat.get("conversation_id")
        if part and isinstance(ref, str) and ref.strip():
            refs[part] = ref.strip()
    return refs


def _dispatch_recipients(packets: list[dict[str, Any]], thread_refs: dict[str, str]) -> list[dict[str, Any]]:
    """人に見せる宛先と本文。実送信との違いは、送信時に決まる依頼 ID だけ。"""
    return [
        {
            "provider": pkt["provider"],
            "threadRef": thread_refs.get(pkt["provider"]),
            "instruction": f"{pkt['instruction']}\n\n{request_line('送信時に付番')}",
        }
        for pkt in packets
    ]


def _reviewed_digest(slug: str, recipients: list[dict[str, Any]]) -> str:
    raw = json.dumps([slug, recipients], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def preview_deck_dispatch(root: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """実送信の前に人が確かめる宛先と全文を、何も書かずに返す。"""
    parsed = _parse_dispatch(payload)
    if "ok" in parsed:
        return parsed
    slug = parsed["slug"]
    plan = build_role_packets(
        topic_slug=slug, prompt=parsed["prompt"], mode_name=parsed["mode"],
        providers=parsed["providers"], repos=[root.name],
    )
    recipients = _dispatch_recipients(plan["packets"], _seat_thread_refs(root, slug))
    return {"ok": True, "recipients": recipients, "reviewedDigest": _reviewed_digest(slug, recipients)}


def _parse_dispatch(payload: dict[str, Any]) -> dict[str, Any]:
    """依頼の入力を検査する。不正なら ok=False の応答をそのまま返す。"""
    raw_slug = str(payload.get("topicSlug") or "").strip()
    prompt = str(payload.get("prompt") or "").strip()
    mode = str(payload.get("mode") or "設計").strip()
    providers = payload.get("providers") or []
    try:
        slug = validate_slug(raw_slug)
    except ValueError:
        return {"ok": False, "message": "不正な topicSlug です"}
    if not prompt:
        return {"ok": False, "message": "prompt が空です"}
    try:
        names = providers if isinstance(providers, list) else []
        "".join(map(str, [prompt, mode, payload.get("idempotencyKey"), *names])).encode("utf-8")
    except UnicodeEncodeError:
        return {"ok": False, "status_code": 400, "message": "送れない文字が含まれています"}
    if not isinstance(providers, list) or not providers:
        return {"ok": False, "status_code": 400, "message": "送信先プロバイダが未指定です"}
    clean_providers = list(dict.fromkeys(
        str(p).strip().lower()
        for p in providers
        if str(p).strip() and str(p).strip().lower() not in _EXCLUDED_DISPATCH_PROVIDERS
    ))
    if not clean_providers:
        return {"ok": False, "status_code": 400, "message": "送信可能な AI 席が指定されていません（Chrome は除外）"}
    return {"slug": slug, "prompt": prompt, "mode": mode, "providers": clean_providers}


def enqueue_deck_dispatch(
    root: Path,
    payload: dict[str, Any],
    *,
    registry: AdapterRegistry | None = None,
    nmg_bridge: NexusMemoryGraphBridge | None = None,
) -> dict[str, Any]:
    """左パネルからの1セッション入力を neku_mode 展開＋NMG Fail-Open＋Adapter安全縮退で記録・実送信する。"""
    parsed = _parse_dispatch(payload)
    if "ok" in parsed:
        return parsed
    slug, prompt, mode, clean_providers = (parsed[k] for k in ("slug", "prompt", "mode", "providers"))
    dry_run = bool(payload.get("dryRun", True))

    reg = registry or AdapterRegistry()
    nmg = nmg_bridge or NexusMemoryGraphBridge(endpoint=None)
    knowledge = nmg.search_knowledge(prompt[:200])

    tdir = topic_dir(root, slug)
    thread_refs = _seat_thread_refs(root, slug)

    raw_idemp = str(payload.get("idempotencyKey") or "").strip()
    idempotency_key = raw_idemp[:64] if raw_idemp else ""

    # 破損キューファイルがある場合は送信予約・実送信に入る前に fail-closed で停止する
    queue_dir = tdir / "scratch"
    queue_path = queue_dir / "deck_dispatch_queue.json"
    if queue_path.exists():
        try:
            pre_loaded = json.loads(queue_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {
                "ok": False,
                "status_code": 500,
                "message": "ディスパッチキューファイルが破損しているため安全停止しました（上書き防止）",
            }
        if not isinstance(pre_loaded, list):
            return {
                "ok": False,
                "status_code": 500,
                "message": "ディスパッチキューの形式が不正なため安全停止しました（上書き防止）",
            }

    plan = build_role_packets(
        topic_slug=slug,
        prompt=prompt,
        mode_name=mode,
        providers=clean_providers,
        repos=[root.name],
    )

    # ClaimBeforeSend + AtMostOneSend: 実送信時は FileLock 下で重複検査と予約 claim 作成を原子的に行う
    inv_ids = [f"deck-{uuid.uuid4().hex[:8]}" for _ in plan["packets"]]
    if not dry_run:
        digest = _reviewed_digest(slug, _dispatch_recipients(plan["packets"], thread_refs))
        if not hmac.compare_digest(str(payload.get("reviewedDigest") or "").encode("utf-8", "replace"), digest.encode("utf-8")):
            return {
                "ok": False,
                "status_code": 409,
                "message": "確認した宛先・本文と送る内容が一致しないため送信しませんでした。もう一度確認してください",
            }
        requested_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        for pkt, inv_id in zip(plan["packets"], inv_ids):
            pkt["instruction"] += f"\n\n{request_line(inv_id)}"

        def _reserve_claims(_tdir: Path, journal: dict[str, Any]) -> bool:
            invs = journal.setdefault("invocations", {})
            if idempotency_key and any(
                isinstance(v, dict) and v.get("idempotency_key") == idempotency_key
                for v in invs.values()
            ):
                return False
            cur_round = int(journal.get("round") or 1)
            for pkt, inv_id in zip(plan["packets"], inv_ids):
                claim_field = (
                    "codex_send_claim" if pkt["provider"] == "codex"
                    else "grok_send_claim" if pkt["provider"] == "grok"
                    else "claude_send_claim" if pkt["provider"] == "claude"
                    else "antigravity_send_claim"
                )
                rec_entry: dict[str, Any] = {
                    "participant": pkt["provider"],
                    "round": cur_round,
                    "state": "prepared",
                    "requested_at": requested_at,
                    claim_field: True,
                }
                if idempotency_key:
                    rec_entry["idempotency_key"] = idempotency_key
                invs[inv_id] = rec_entry
            return True

        reserved = _update_journal(
            root,
            slug,
            _reserve_claims,
            commit_message=f"roundtable-os: claim before send ({slug})",
        )
        if not reserved:
            return {
                "ok": False,
                "status_code": 409,
                "message": "同一 idempotencyKey の依頼は既に予約・送信済みです（二重送信防止）",
            }

    receipts: list[dict[str, Any]] = []
    unknown_receipts: list[dict[str, Any]] = []
    for pkt, inv_id in zip(plan["packets"], inv_ids):
        rec = reg.dispatch_with_safe_fallback(
            provider=pkt["provider"],
            invocation_id=inv_id,
            topic_slug=slug,
            instruction=pkt["instruction"],
            dry_run=dry_run,
            thread_ref=thread_refs.get(pkt["provider"]),
        )
        row = {
            "invocation_id": rec.invocation_id,
            "provider": rec.provider,
            "transport": rec.transport,
            "tier": rec.tier,
            "status": rec.status,
            "detail": rec.detail,
            "fallback_from": rec.fallback_from,
        }
        receipts.append(row)
        if rec.status == "delivery-unknown":
            unknown_receipts.append(row)

    queue_dir = tdir / "scratch"
    queue_dir.mkdir(parents=True, exist_ok=True)
    queue_path = queue_dir / "deck_dispatch_queue.json"
    lock_path = root / ".locks" / slug / "deck_dispatch.lock"

    entry = {
        "queued_at": datetime.now(timezone.utc).isoformat(),
        "topic_slug": slug,
        "mode": plan["mode_label"],
        "dry_run": dry_run,
        "idempotency_key": idempotency_key or None,
        "pstack_flow": plan["pstack_flow"],
        "require_decision_gate": plan["require_decision_gate"],
        "require_ael_check": plan["require_ael_check"],
        "external_knowledge_status": knowledge.status,
        "external_refs": knowledge.hits,
        "prompt": prompt,
        "providers": clean_providers,
        "role_packets": plan["packets"],
        "receipts": receipts,
        "status": "delivery-unknown" if unknown_receipts else ("dispatched" if not dry_run else "queued"),
    }

    with FileLock(lock_path):
        existing: list[dict[str, Any]] = []
        if queue_path.exists():
            try:
                loaded = json.loads(queue_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {
                    "ok": False,
                    "status_code": 500,
                    "message": "ディスパッチキューファイルが破損しているため安全停止しました（上書き防止）",
                }
            if not isinstance(loaded, list):
                return {
                    "ok": False,
                    "status_code": 500,
                    "message": "ディスパッチキューの形式が不正なため安全停止しました（上書き防止）",
                }
            existing = loaded
        existing.append(entry)
        atomic_write(queue_path, json.dumps(existing, ensure_ascii=False, indent=2) + "\n")

    if not dry_run:
        def _finalize_claims(_tdir: Path, journal: dict[str, Any]) -> None:
            invs = journal.setdefault("invocations", {})
            cur_round = int(journal.get("round") or 1)
            for row in receipts:
                inv_id = row["invocation_id"]
                existing_inv = dict(invs.get(inv_id) or {"participant": row["provider"], "round": cur_round})
                if row["status"] == "delivery-unknown":
                    existing_inv["state"] = "delivery-unknown"
                    existing_inv["detail"] = row["detail"]
                elif row["status"] == "delivered":
                    existing_inv["state"] = "delivered"
                    existing_inv["detail"] = row["detail"]
                else:
                    # 予約前または未送信確定で Tier3 手動待機に落ちた場合は claim を外す
                    for ck in ("codex_send_claim", "grok_send_claim", "claude_send_claim", "antigravity_send_claim"):
                        existing_inv.pop(ck, None)
                    existing_inv["state"] = "prepared"
                    existing_inv["detail"] = row["detail"]
                invs[inv_id] = existing_inv

        _update_journal(
            root,
            slug,
            _finalize_claims,
            commit_message=f"roundtable-os: finalize dispatch ({slug})",
        )

    if unknown_receipts:
        return {
            "ok": True,
            "message": f"{len(unknown_receipts)}席で送達不明を検知。自動再送を停止し確認ゲートを起動しました",
            "receipts": receipts,
            "deliveryUnknownCount": len(unknown_receipts),
        }

    delivered_n = sum(1 for r in receipts if r["status"] == "delivered")
    if not dry_run and delivered_n > 0:
        msg = f"{delivered_n}席へ実送信 / {len(receipts) - delivered_n}席をキュー待機へ記録しました"
    else:
        msg = f"{len(clean_providers)}席向けの依頼をキューへ記録しました"
    return {
        "ok": True,
        "message": msg,
        "receipts": receipts,
        "deliveryUnknownCount": 0,
    }


def make_handler(
    root: Path,
    *,
    registry: AdapterRegistry | None = None,
    nmg_bridge: NexusMemoryGraphBridge | None = None,
    sqlew_bridge: SqlewSyncBridge | None = None,
    auth_token: str | None = None,
) -> type[BaseHTTPRequestHandler]:
    reg = registry or AdapterRegistry()
    nmg = nmg_bridge or NexusMemoryGraphBridge(endpoint=None)
    sqlew = sqlew_bridge or SqlewSyncBridge(endpoint=None)
    expected_token = auth_token or ""

    class DeckBridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _check_request_security(self, *, require_auth: bool, require_json: bool) -> bool:
            host = _extract_hostname(self.headers.get("Host") or "")
            if host and host not in _ALLOWED_HOSTS:
                self._send_json(403, {"ok": False, "message": "forbidden host"})
                return False
            origin = (self.headers.get("Origin") or "").strip()
            if origin:
                self._send_json(403, {"ok": False, "message": "cross-origin request blocked"})
                return False
            if require_auth and expected_token:
                got = self.headers.get("X-Roundtable-Token") or ""
                if not hmac.compare_digest(got, expected_token):
                    self._send_json(401, {"ok": False, "message": "unauthorized"})
                    return False
            if require_json:
                ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    self._send_json(415, {"ok": False, "message": "application/json required"})
                    return False
            return True

        def _read_json_body(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"ok": False, "message": "invalid content-length"})
                return None
            if length <= 0 or length > 256 * 1024:
                self._send_json(400, {"ok": False, "message": "invalid payload size"})
                return None
            try:
                parsed = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._send_json(400, {"ok": False, "message": "invalid json"})
                return None
            if not isinstance(parsed, dict):
                self._send_json(400, {"ok": False, "message": "json object required"})
                return None
            return parsed

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            if parsed.path == "/api/health":
                if not self._check_request_security(require_auth=False, require_json=False):
                    return
                self._send_json(200, {"ok": True, "rootName": root.name, "authRequired": bool(expected_token)})
                return
            if not self._check_request_security(require_auth=True, require_json=False):
                return
            if parsed.path == "/api/state":
                qs = parse_qs(parsed.query)
                active_slug = (qs.get("active_slug") or [None])[0]
                try:
                    self._send_json(200, build_deck_state(root, active_slug=active_slug, registry=reg))
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                return
            if parsed.path == "/api/adapters":
                self._send_json(200, {"ok": True, "adapters": reg.list_health()})
                return
            if parsed.path == "/api/usage":
                self._send_json(200, {"ok": True, "usages": reg.list_usage()})
                return
            if parsed.path == "/api/topic-detail":
                qs = parse_qs(parsed.query)
                slug = (qs.get("slug") or [""])[0]
                try:
                    self._send_json(200, build_topic_detail(root, slug))
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return
            if parsed.path == "/api/discover-sessions":
                qs = parse_qs(parsed.query)
                repo_filter = (qs.get("repo") or [None])[0]
                try:
                    limit = int((qs.get("limit") or ["20"])[0])
                except ValueError:
                    limit = 20
                found = discover_local_sessions(repo_filter=repo_filter, limit=limit)
                self._send_json(200, {"ok": True, "sessions": found})
                return
            if parsed.path == "/api/memory/search":
                qs = parse_qs(parsed.query)
                query = (qs.get("q") or [""])[0]
                topic = (qs.get("topic") or [None])[0] or None
                actor_type = (qs.get("actor_type") or [None])[0] or None
                include_sup = (qs.get("include_superseded") or ["0"])[0] in {"1", "true", "yes"}
                try:
                    limit = int((qs.get("limit") or ["30"])[0])
                except ValueError:
                    limit = 30
                try:
                    res = search_memory(
                        root,
                        query,
                        topic_slug=topic,
                        actor_type=actor_type,
                        include_superseded=include_sup,
                        limit=limit,
                    )
                    self._send_json(200, {"ok": True, **res})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return
            if parsed.path == "/api/ai-profiles":
                self._send_json(200, {"ok": True, "profiles": list_profiles()})
                return
            self._send_json(404, {"ok": False, "message": "not found"})

        def do_POST(self) -> None:
            if not self._check_request_security(require_auth=True, require_json=True):
                return
            payload = self._read_json_body()
            if payload is None:
                return

            if self.path == "/api/topics":
                try:
                    raw_repos = payload.get("repos")
                    raw_providers = payload.get("providers")
                    if raw_repos is not None and not isinstance(raw_repos, list):
                        raise ValueError("repos must be a list")
                    if raw_providers is not None and not isinstance(raw_providers, list):
                        raise ValueError("providers must be a list")
                    created = create_topic_workspace(
                        root,
                        slug=str(payload.get("slug") or ""),
                        title=str(payload.get("title") or ""),
                        repos=raw_repos if raw_repos is not None else [root.name],
                        providers=[str(p) for p in raw_providers] if raw_providers is not None else ["antigravity", "claude", "codex", "grok"],
                    )
                    self._send_json(200, {"ok": True, "topic": created})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/bind-seat":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    res = bind_seat_session(
                        root,
                        slug,
                        seat_id=(str(payload.get("seatId")) if payload.get("seatId") else None),
                        provider=(str(payload.get("provider")) if payload.get("provider") else None),
                        thread_ref=str(payload.get("threadRef") or ""),
                        window_hint=(str(payload.get("windowHint")) if payload.get("windowHint") else None),
                        display_title=(str(payload.get("title")) if payload.get("title") else None),
                    )
                    self._send_json(200, {"ok": True, "binding": res})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/collect":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    collected = collect_topic_responses(root, slug)
                    extracted_questions = 0
                    extracted_ideas = 0
                    for item in collected.get("collected") or []:
                        if not isinstance(item, dict):
                            continue
                        summary_txt = str(item.get("rawExcerpt") or item.get("summary") or item.get("excerpt") or "")
                        actor_id = str(item.get("seatId") or item.get("provider") or "seat")
                        provider = str(item.get("provider") or actor_id)
                        signals = extract_structured_signals(summary_txt, from_actor=actor_id, provider=provider)
                        for q in signals["questions"]:
                            ask_targeted_question(
                                root,
                                topic_slug=slug,
                                from_actor_type="ai",
                                from_actor_id=q["fromActorId"],
                                to_actor_id=q["toActorId"],
                                question_text=q["questionText"],
                                blocking=bool(q["blocking"]),
                            )
                            extracted_questions += 1
                        for idea in signals["ideas"]:
                            record_improvement_idea(
                                root,
                                source_topic_slug=slug,
                                actor_type="ai",
                                actor_id=idea["actorId"],
                                provider=idea["provider"],
                                title=idea["title"],
                                detail=idea["detail"],
                                impact_score=int(idea["impactScore"]),
                            )
                            extracted_ideas += 1
                    sync_topic_to_memory(root, slug)
                    self._send_json(200, {
                        "ok": True,
                        **collected,
                        "extractedQuestions": extracted_questions,
                        "extractedIdeas": extracted_ideas,
                    })
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/relay-round":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    raw_providers = payload.get("providers")
                    raw_quotes = payload.get("quotedOpinions")
                    if raw_providers is not None and not isinstance(raw_providers, list):
                        raise ValueError("providers must be a list")
                    if raw_quotes is not None and not isinstance(raw_quotes, list):
                        raise ValueError("quotedOpinions must be a list")
                    open_qs = list_targeted_questions(root, topic_slug=slug, status="open")
                    relayed = build_relay_packets(
                        root,
                        slug,
                        focus_prompt=str(payload.get("focusPrompt") or ""),
                        target_providers=[str(p) for p in (raw_providers or [])],
                        quoted_opinions=raw_quotes or [],
                        open_questions=open_qs,
                    )
                    sync_topic_to_memory(root, slug)
                    self._send_json(200, {"ok": True, "relay": relayed})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/dispatch-preview":
                shown = preview_deck_dispatch(root, payload)
                self._send_json(200 if shown["ok"] else 400, shown)
                return

            if self.path == "/api/dispatch":
                try:
                    result = enqueue_deck_dispatch(root, payload, registry=reg, nmg_bridge=nmg)
                    status_code = 200 if result["ok"] else int(result.get("status_code") or 400)
                    self._send_json(status_code, result)
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                return

            if self.path == "/api/adopt":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    record = adopt_spec(
                        root,
                        slug,
                        text=str(payload.get("text") or ""),
                        reason=str(payload.get("reason") or ""),
                        response_ids=payload.get("responseIds") or [],
                        rejected_alternatives=payload.get("rejectedAlternatives") or [],
                        constraints=payload.get("constraints") or [],
                    )
                    sync_res = sqlew.sync_decision(record)
                    repo_specs: list[dict[str, Any]] = []
                    jp = topic_dir(root, validate_slug(slug)) / "journal.json"
                    if jp.exists():
                        try:
                            loaded_j = json.loads(jp.read_text(encoding="utf-8"))
                            if isinstance(loaded_j, dict) and isinstance(loaded_j.get("repo_specs"), list):
                                repo_specs = [s for s in loaded_j["repo_specs"] if isinstance(s, dict)]
                        except (OSError, ValueError):
                            repo_specs = []
                    has_any_path = any(isinstance(s.get("path"), str) and s["path"].strip() for s in repo_specs)
                    ael_res = (
                        check_multi_repo_ael(repo_specs)
                        if has_any_path
                        else _normalize_single_ael_result(check_ael_spec(root))
                    )
                    sync_topic_to_memory(root, slug)
                    self._send_json(200, {
                        "ok": True,
                        "decision": record,
                        "sqlew": sync_res,
                        "ael": ael_res,
                    })
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/learn":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    rec = record_learning(
                        root,
                        slug,
                        card_id=str(payload.get("cardId") or ""),
                        title=str(payload.get("title") or ""),
                        status=str(payload.get("status") or ""),
                        memo=str(payload.get("memo") or ""),
                    )
                    sync_topic_to_memory(root, slug)
                    self._send_json(200, {"ok": True, "learning": rec})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/handoff-impl":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    clean_slug = validate_slug(slug)
                    rec = prepare_worktree_handoff(
                        root,
                        clean_slug,
                        target_repo=str(payload.get("targetRepo") or root.name),
                        worktree_branch=str(payload.get("worktreeBranch") or f"feat/{clean_slug}"),
                        provider=str(payload.get("provider") or "codex"),
                        allowed_scope=str(payload.get("allowedScope") or "**"),
                        acceptance_criteria=payload.get("acceptanceCriteria") or [],
                    )
                    spec_ver = str(rec.get("spec_version") or "")
                    spec_md = ""
                    if spec_ver:
                        sp = topic_dir(root, clean_slug) / "specs" / f"spec_{spec_ver}.md"
                        if sp.is_file():
                            spec_md = sp.read_text(encoding="utf-8")
                    handoff_prompt = _build_handoff_prompt(clean_slug, rec, spec_md)
                    sync_topic_to_memory(root, clean_slug)
                    self._send_json(200, {"ok": True, "handoff": rec, "handoffPrompt": handoff_prompt})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/impl-result":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    clean_slug = validate_slug(slug)
                    summary_txt = str(payload.get("summary") or "").strip()
                    if not summary_txt:
                        raise ValueError("summary is required")
                    rec = record_impl_result(
                        root,
                        clean_slug,
                        handoff_id=str(payload.get("handoffId") or "").strip(),
                        summary=summary_txt,
                        evidence=str(payload.get("evidence") or "").strip(),
                        commit_sha=str(payload.get("commitSha") or "").strip(),
                    )
                    sync_topic_to_memory(root, clean_slug)
                    self._send_json(200, {"ok": True, "result": rec})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/consensus/evaluate":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    clean_slug = validate_slug(slug)
                    tdir = topic_dir(root, clean_slug)
                    raw_ops = payload.get("opinions")
                    if raw_ops is None:
                        by_seat, _diffs = _read_collected_opinions(tdir)
                        ops = list(by_seat.values())
                    elif isinstance(raw_ops, list):
                        ops = [o for o in raw_ops if isinstance(o, dict)]
                    else:
                        raise ValueError("opinions must be a list")
                    open_qs = list_targeted_questions(root, topic_slug=clean_slug, status="open")
                    open_blocking = sum(1 for q in open_qs if q.get("blocking"))
                    res = evaluate_round_consensus(
                        ops,
                        open_blocking_questions=open_blocking,
                        conflict_kind_hint=(str(payload.get("conflictKind")) if payload.get("conflictKind") else None),
                    )
                    auto_decision = None
                    if res["autoProceed"] and bool(payload.get("allowAutoAdopt")):
                        spec_text = str(payload.get("specText") or "").strip()
                        if not spec_text:
                            spec_text = "\n".join(
                                f"- [{op.get('provider', op.get('seatId', 'seat'))}] {str(op.get('summary') or '').strip()}"
                                for op in ops
                                if str(op.get("summary") or "").strip()
                            ) or f"{clean_slug}: 全席一致による自動採用"
                        adopt_rec = adopt_spec(
                            root,
                            clean_slug,
                            text=spec_text,
                            reason=res["rationale"],
                            response_ids=res["agreeActors"],
                            decided_by_type="system",
                            decided_by_id="consensus",
                            decision_kind="unanimous_auto",
                        )
                        ver = str(adopt_rec.get("spec_version") or "v1")
                        auto_decision = record_decision(
                            root,
                            topic_slug=clean_slug,
                            decision_kind="unanimous_auto",
                            decided_by_type="system",
                            decided_by_id="consensus",
                            summary=f"Spec {ver} 採用",
                            rationale=res["rationale"],
                            adopted_from_actors=res["agreeActors"],
                            evidence_uris=[f"topic://{clean_slug}/specs/spec_{ver}.md"],
                            reversible=True,
                            decision_id=adopt_decision_id(clean_slug, str(adopt_rec["id"])),
                        )
                    conflict_card = None
                    if (
                        not res["autoProceed"]
                        and bool(payload.get("openConflict"))
                        and res["stage"] in {"empirical_tiebreak", "prototype_arena", "chair_escalation"}
                    ):
                        kind_map = {
                            "empirical_tiebreak": "empirical",
                            "prototype_arena": "design",
                            "chair_escalation": str(payload.get("conflictKind") or "preference"),
                        }
                        ckind = kind_map[res["stage"]]
                        if ckind not in {"empirical", "design", "preference", "irreversible"}:
                            ckind = "preference"
                        conflict_card = open_conflict(
                            root,
                            topic_slug=clean_slug,
                            title=str(payload.get("conflictTitle") or f"{clean_slug} 合議対立"),
                            conflict_kind=ckind,
                            positions=ops,
                        )
                    self._send_json(200, {
                        "ok": True,
                        "consensus": res,
                        "autoDecision": auto_decision,
                        "conflict": conflict_card,
                        "statechartMermaid": render_statechart_mermaid(res["stage"]),
                    })
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/conflicts/open":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    card = open_conflict(
                        root,
                        topic_slug=slug,
                        title=str(payload.get("title") or ""),
                        conflict_kind=str(payload.get("conflictKind") or "design"),
                        positions=payload.get("positions") if isinstance(payload.get("positions"), list) else [],
                    )
                    self._send_json(200, {"ok": True, "conflict": card})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/conflicts/prototype":
                try:
                    score_val = _parse_finite_float(payload, "score", default=0.0)
                    latency_val = _parse_finite_float(payload, "latencyMs", default=None)
                    card = add_prototype_benchmark(
                        root,
                        str(payload.get("conflictId") or ""),
                        proto_id=str(payload.get("protoId") or ""),
                        label=str(payload.get("label") or ""),
                        owner=str(payload.get("owner") or "unknown"),
                        passed=bool(payload.get("passed")),
                        score=float(score_val if score_val is not None else 0.0),
                        latency_ms=latency_val,
                        notes=str(payload.get("notes") or ""),
                    )
                    ranking = rank_prototype_benchmarks(card["prototypes"]) if card["prototypes"] else None
                    self._send_json(200, {"ok": True, "conflict": card, "ranking": ranking})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/conflicts/resolve":
                try:
                    res = resolve_conflict(
                        root,
                        str(payload.get("conflictId") or ""),
                        strategy=str(payload.get("strategy") or "weighted_chair"),
                        winner_id=str(payload.get("winnerId") or ""),
                        rationale=str(payload.get("rationale") or ""),
                        decided_by_type=str(payload.get("decidedByType") or "human"),
                        decided_by_id=str(payload.get("decidedById") or "chair"),
                        evidence_uris=(payload.get("evidenceUris") if isinstance(payload.get("evidenceUris"), list) else None),
                        adopted_from_actors=(payload.get("adoptedFromActors") if isinstance(payload.get("adoptedFromActors"), list) else None),
                    )
                    self._send_json(200, {"ok": True, **res})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/questions/ask":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    q = ask_targeted_question(
                        root,
                        topic_slug=slug,
                        from_actor_type=str(payload.get("fromActorType") or "human"),
                        from_actor_id=str(payload.get("fromActorId") or "chair"),
                        to_actor_id=str(payload.get("toActorId") or ""),
                        question_text=str(payload.get("questionText") or ""),
                        blocking=bool(payload.get("blocking")),
                    )
                    self._send_json(200, {"ok": True, "question": q})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/questions/answer":
                try:
                    q = answer_targeted_question(
                        root,
                        str(payload.get("questionId") or ""),
                        answer_text=str(payload.get("answerText") or ""),
                        answered_by_type=str(payload.get("answeredByType") or "ai"),
                        answered_by_id=str(payload.get("answeredById") or "unknown"),
                        source_uri=(str(payload.get("sourceUri")) if payload.get("sourceUri") else None),
                    )
                    self._send_json(200, {"ok": True, "question": q})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/ideas/record":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    impact = _parse_strict_int(payload, "impactScore", default=3)
                    idea = record_improvement_idea(
                        root,
                        source_topic_slug=slug,
                        actor_type=str(payload.get("actorType") or "ai"),
                        actor_id=str(payload.get("actorId") or "unknown"),
                        provider=str(payload.get("provider") or ""),
                        title=str(payload.get("title") or ""),
                        detail=str(payload.get("detail") or ""),
                        impact_score=int(impact if impact is not None else 3),
                    )
                    self._send_json(200, {"ok": True, "idea": idea})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/ideas/promote":
                try:
                    idea_id = str(payload.get("ideaId") or "").strip()
                    new_slug = validate_slug(str(payload.get("newTopicSlug") or ""))
                    new_title = str(payload.get("newTopicTitle") or new_slug).strip()
                    raw_repos = payload.get("repos")
                    raw_providers = payload.get("providers")
                    if raw_repos is not None and not isinstance(raw_repos, list):
                        raise ValueError("repos must be a list")
                    if raw_providers is not None and not isinstance(raw_providers, list):
                        raise ValueError("providers must be a list")
                    existing_idea = get_idea(root, idea_id)
                    if existing_idea["status"] != "open":
                        raise ValueError(f"idea is not open for promotion: {idea_id} (status={existing_idea['status']})")
                    created = create_topic_workspace(
                        root,
                        slug=new_slug,
                        title=new_title,
                        repos=raw_repos if raw_repos is not None else [root.name],
                        providers=[str(p) for p in raw_providers] if raw_providers is not None else ["antigravity", "claude", "codex", "grok"],
                    )
                    promoted = promote_idea(root, idea_id, new_slug)
                    sync_topic_to_memory(root, new_slug)
                    self._send_json(200, {"ok": True, "idea": promoted, "topic": created})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/memory/consolidate":
                try:
                    res = consolidate_memory(root)
                    self._send_json(200, {"ok": True, **res})
                except (LedgerError, LockTimeout) as exc:
                    self._send_json(409, {"ok": False, "message": f"台帳またはロック競合で安全停止しました: {exc}"})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            self._send_json(404, {"ok": False, "message": "not found"})

    return DeckBridgeHandler


def create_server(
    root: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    auth_token: str | None = None,
) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24) if auth_token is None else auth_token
    server = ThreadingHTTPServer((host, port), make_handler(root, auth_token=token))
    server.auth_token = token  # type: ignore[attr-defined]
    return server


def _write_token_file(root: Path, token: str) -> Path:
    token_path = root / ".locks" / ".deck_token"
    token_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    return token_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Roundtable Deck local HTTP bridge")
    parser.add_argument("--root", required=True, help="External Git ROOT containing minutes/")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    env_token = os.environ.get("ROUNDTABLE_DECK_TOKEN", "").strip()
    token = env_token or secrets.token_urlsafe(24)
    server = create_server(root, host=args.host, port=args.port, auth_token=token)
    if not env_token:
        _write_token_file(root, token)
        print(f"Roundtable Deck bridge listening on http://{args.host}:{args.port} (token saved under .locks/.deck_token)")
    else:
        print(f"Roundtable Deck bridge listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
