"""Roundtable Deck (Swift GUI) 向けの常駐ローカル HTTP ブリッジ。

標準ライブラリのみで 127.0.0.1 に待受けし、毎回の CLI 起動オーバーヘッドを
なくして 1〜5ms で議事録 SSOT の投影・neku_mode ディスパッチ・人間裁定・
学習カード棚・隔離 worktree 受渡し・残量/アダプタ観測を提供する。
"""
from __future__ import annotations

import argparse
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .atomicio import atomic_write
from .filelock import FileLock
from .mcp_bridge import NexusMemoryGraphBridge, SqlewSyncBridge
from .neku_mode import build_role_packets, check_ael_spec
from .paths import topic_dir, validate_slug
from .read_model import export_topic
from .roundtable_os import (
    adopt_spec,
    build_relay_packets,
    create_topic_workspace,
    prepare_worktree_handoff,
    record_learning,
    summarize_topic_os_state,
)
from .seat_adapters import AdapterRegistry

_PROVIDER_LABELS = {
    "antigravity": ("Antigravity", "司令塔・統合"),
    "claude": ("Claude", "構造設計"),
    "codex": ("Codex", "並列実装"),
    "cursor": ("Cursor", "UI・リファクタ"),
    "grok": ("Grok", "逆張りレビュー"),
    "chatgpt": ("ChatGPT", "UX・別案"),
}


_AEL_CACHE_LOCK = threading.Lock()
_AEL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_AEL_CACHE_TTL_S = 60.0


def _get_cached_ael_status(root: Path) -> dict[str, Any]:
    """/api/state をブロックしないよう .ael/ 未構成は即返却し、存在時は TTL キャッシュする。"""
    if not (root / ".ael").exists():
        return {"status": "not_configured", "detail": ".ael/ 未構成"}
    key = str(root.resolve())
    now = time.monotonic()
    with _AEL_CACHE_LOCK:
        cached = _AEL_CACHE.get(key)
        if cached and (now - cached[0]) < _AEL_CACHE_TTL_S:
            return cached[1]
        _AEL_CACHE[key] = (now, {"status": "checking", "detail": "非同期検査中"})

    def _runner() -> None:
        res = check_ael_spec(root)
        with _AEL_CACHE_LOCK:
            _AEL_CACHE[key] = (time.monotonic(), res)

    threading.Thread(target=_runner, daemon=True).start()
    return cached[1] if cached else {"status": "checking", "detail": "非同期検査中"}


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
                invs = inv_by_participant.get(part_key, [])
                latest_state = str(invs[-1].get("state")) if invs else "idle"
                mapped = _map_state(latest_state)
                _, default_role = _PROVIDER_LABELS[provider]
                threads.append({
                    "id": str(seat.get("id") or f"{slug}-{part_key}"),
                    "provider": provider,
                    "role": default_role,
                    "title": str(seat.get("title") or part_key),
                    "repoName": root.name,
                    "status": mapped,
                    "updatedAgo": f"R{exported['topic'].get('round') or 1}",
                    "isSubthread": False,
                    "summary": f"状態: {latest_state} / transport: {seat.get('transport') or 'manual'}",
                    "windowHint": seat.get("window_hint") or seat.get("title") or root.name,
                    "threadRef": seat.get("conversation_id") or seat.get("thread_ref"),
                })

            has_unknown = any(t["status"] == "waitingHuman" for t in threads)
            running_count = sum(1 for t in threads if t["status"] == "running")
            stale_count = os_summary["stale_results_count"]
            spec_tag = f" ({os_summary['latest_spec_version']})" if os_summary["latest_spec_version"] else ""
            phase_label = (
                f"版ズレ検知 {stale_count}件" if stale_count > 0
                else "判断ゲート待ち" if has_unknown
                else f"{running_count}席 稼働中{spec_tag}" if running_count > 0
                else f"合議待機中{spec_tag}"
            )
            gate_reason = (
                "送達不明または確認待ちの席があります。内容を確認してから次へ進んでください。"
                if has_unknown else None
            )

            sessions.append({
                "id": f"sess-{slug}",
                "slug": slug,
                "title": slug,
                "repos": [root.name],
                "mode": "設計",
                "phaseLabel": phase_label,
                "gateReason": gate_reason,
                "threads": threads,
            })

    chosen_id = (
        f"sess-{active_slug}"
        if active_slug and any(s["slug"] == active_slug for s in sessions)
        else (sessions[0]["id"] if sessions else "")
    )
    ael_info = _get_cached_ael_status(root)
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
    }


def enqueue_deck_dispatch(
    root: Path,
    payload: dict[str, Any],
    *,
    registry: AdapterRegistry | None = None,
    nmg_bridge: NexusMemoryGraphBridge | None = None,
) -> dict[str, Any]:
    """左パネルからの1セッション入力を neku_mode 展開＋NMG Fail-Open＋Adapter安全縮退で記録する。"""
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
    if not isinstance(providers, list) or not providers:
        return {"ok": False, "message": "送信先プロバイダが未指定です"}

    reg = registry or AdapterRegistry()
    nmg = nmg_bridge or NexusMemoryGraphBridge(endpoint=None)
    knowledge = nmg.search_knowledge(prompt[:200])

    plan = build_role_packets(
        topic_slug=slug,
        prompt=prompt,
        mode_name=mode,
        providers=[str(p) for p in providers],
        repos=[root.name],
    )

    receipts: list[dict[str, Any]] = []
    for pkt in plan["packets"]:
        inv_id = f"deck-{uuid.uuid4().hex[:8]}"
        rec = reg.dispatch_with_safe_fallback(
            provider=pkt["provider"],
            invocation_id=inv_id,
            topic_slug=slug,
            instruction=pkt["instruction"],
            dry_run=True,
        )
        receipts.append({
            "invocation_id": rec.invocation_id,
            "provider": rec.provider,
            "transport": rec.transport,
            "tier": rec.tier,
            "status": rec.status,
            "detail": rec.detail,
            "fallback_from": rec.fallback_from,
        })

    tdir = topic_dir(root, slug)
    queue_dir = tdir / "scratch"
    queue_dir.mkdir(parents=True, exist_ok=True)
    queue_path = queue_dir / "deck_dispatch_queue.json"
    lock_path = root / ".locks" / slug / "deck_dispatch.lock"

    entry = {
        "queued_at": datetime.now(timezone.utc).isoformat(),
        "topic_slug": slug,
        "mode": plan["mode_label"],
        "pstack_flow": plan["pstack_flow"],
        "require_decision_gate": plan["require_decision_gate"],
        "require_ael_check": plan["require_ael_check"],
        "external_knowledge_status": knowledge.status,
        "external_refs": knowledge.hits,
        "prompt": prompt,
        "providers": [str(p) for p in providers],
        "role_packets": plan["packets"],
        "receipts": receipts,
        "status": "queued",
    }

    with FileLock(lock_path):
        existing: list[dict[str, Any]] = []
        if queue_path.exists():
            try:
                loaded = json.loads(queue_path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    existing = loaded
            except (OSError, ValueError):
                existing = []
        existing.append(entry)
        atomic_write(queue_path, json.dumps(existing, ensure_ascii=False, indent=2) + "\n")

    return {
        "ok": True,
        "message": f"{len(providers)}席向けの依頼をキューへ記録しました",
        "receipts": receipts,
    }


def make_handler(
    root: Path,
    *,
    registry: AdapterRegistry | None = None,
    nmg_bridge: NexusMemoryGraphBridge | None = None,
    sqlew_bridge: SqlewSyncBridge | None = None,
) -> type[BaseHTTPRequestHandler]:
    reg = registry or AdapterRegistry()
    nmg = nmg_bridge or NexusMemoryGraphBridge(endpoint=None)
    sqlew = sqlew_bridge or SqlewSyncBridge(endpoint=None)

    class DeckBridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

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
                self._send_json(200, {"ok": True, "rootName": root.name})
                return
            if parsed.path == "/api/state":
                qs = parse_qs(parsed.query)
                active_slug = (qs.get("active_slug") or [None])[0]
                self._send_json(200, build_deck_state(root, active_slug=active_slug, registry=reg))
                return
            if parsed.path == "/api/adapters":
                self._send_json(200, {"ok": True, "adapters": reg.list_health()})
                return
            if parsed.path == "/api/usage":
                self._send_json(200, {"ok": True, "usages": reg.list_usage()})
                return
            self._send_json(404, {"ok": False, "message": "not found"})

        def do_POST(self) -> None:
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
                        repos=[str(r) for r in raw_repos] if raw_repos is not None else [root.name],
                        providers=[str(p) for p in raw_providers] if raw_providers is not None else ["antigravity", "claude", "codex", "grok"],
                    )
                    self._send_json(200, {"ok": True, "topic": created})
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
                    relayed = build_relay_packets(
                        root,
                        slug,
                        focus_prompt=str(payload.get("focusPrompt") or ""),
                        target_providers=[str(p) for p in (raw_providers or [])],
                        quoted_opinions=raw_quotes or [],
                    )
                    self._send_json(200, {"ok": True, "relay": relayed})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/dispatch":
                result = enqueue_deck_dispatch(root, payload, registry=reg, nmg_bridge=nmg)
                self._send_json(200 if result["ok"] else 400, result)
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
                    ael_res = check_ael_spec(root)
                    self._send_json(200, {
                        "ok": True,
                        "decision": record,
                        "sqlew": sync_res,
                        "ael": ael_res,
                    })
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
                    self._send_json(200, {"ok": True, "learning": rec})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            if self.path == "/api/handoff-impl":
                try:
                    slug = str(payload.get("topicSlug") or "").strip()
                    rec = prepare_worktree_handoff(
                        root,
                        slug,
                        target_repo=str(payload.get("targetRepo") or root.name),
                        worktree_branch=str(payload.get("worktreeBranch") or f"feat/{slug}"),
                        provider=str(payload.get("provider") or "codex"),
                        allowed_scope=str(payload.get("allowedScope") or "**"),
                        acceptance_criteria=payload.get("acceptanceCriteria") or [],
                    )
                    self._send_json(200, {"ok": True, "handoff": rec})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "message": str(exc)})
                return

            self._send_json(404, {"ok": False, "message": "not found"})

    return DeckBridgeHandler


def create_server(root: Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Roundtable Deck local HTTP bridge")
    parser.add_argument("--root", required=True, help="External Git ROOT containing minutes/")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    server = create_server(Path(args.root).resolve(), host=args.host, port=args.port)
    print(f"Roundtable Deck bridge listening on http://{args.host}:{args.port} (root={args.root})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
