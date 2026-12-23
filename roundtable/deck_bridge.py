"""Roundtable Deck (Swift GUI) 向けの常駐ローカル HTTP ブリッジ。

標準ライブラリのみで 127.0.0.1 に待受けし、毎回の CLI 起動オーバーヘッドを
なくして 1〜5ms で議事録 SSOT の投影とディスパッチ受付を返す。
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .atomicio import atomic_write
from .filelock import FileLock
from .neku_mode import build_role_packets
from .read_model import export_topic

_PROVIDER_LABELS = {
    "antigravity": ("Antigravity", "司令塔・統合"),
    "claude": ("Claude", "構造設計"),
    "codex": ("Codex", "並列実装"),
    "cursor": ("Cursor", "UI・リファクタ"),
    "grok": ("Grok", "逆張りレビュー"),
    "chatgpt": ("ChatGPT", "UX・別案"),
}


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


def build_deck_state(root: Path, active_slug: str | None = None) -> dict[str, Any]:
    """外部 Git ROOT の minutes/ を走査して Swift DeckState 互換の辞書を返す。"""
    minutes_root = root / "minutes"
    sessions: list[dict[str, Any]] = []

    if minutes_root.is_dir():
        slugs = sorted(p.name for p in minutes_root.iterdir() if p.is_dir())
        for slug in slugs:
            exported = export_topic(root, slug)
            if exported.get("status") != "available":
                continue

            threads: list[dict[str, Any]] = []
            inv_by_participant: dict[str, list[dict[str, Any]]] = {}
            for inv in exported.get("invocations", []):
                part = str(inv.get("participant") or "other")
                inv_by_participant.setdefault(part, []).append(inv)

            for seat in exported.get("seats", []):
                provider = str(seat.get("provider") or "claude")
                if provider not in _PROVIDER_LABELS:
                    provider = "claude"
                part = str(seat.get("participant") or provider)
                invs = inv_by_participant.get(part, [])
                latest_state = str(invs[-1].get("state")) if invs else "idle"
                mapped = _map_state(latest_state)
                _, default_role = _PROVIDER_LABELS[provider]
                threads.append({
                    "id": str(seat.get("id") or f"{slug}-{part}"),
                    "provider": provider,
                    "role": default_role,
                    "title": str(seat.get("title") or part),
                    "repoName": root.name,
                    "status": mapped,
                    "updatedAgo": f"R{exported['topic'].get('round') or 1}",
                    "isSubthread": False,
                    "summary": f"状態: {latest_state} / transport: {seat.get('transport') or 'manual'}",
                })

            has_unknown = any(t["status"] == "waitingHuman" for t in threads)
            running_count = sum(1 for t in threads if t["status"] == "running")
            phase_label = (
                "判断ゲート待ち" if has_unknown
                else f"{running_count}席 稼働中" if running_count > 0
                else "合議待機中"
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

    usages = [
        {"id": "u-agy", "provider": "antigravity", "usedPercent": 5, "remainingLabel": "計測待機", "resetAtLabel": "--"},
        {"id": "u-claude", "provider": "claude", "usedPercent": 0, "remainingLabel": "計測待機", "resetAtLabel": "--"},
        {"id": "u-codex", "provider": "codex", "usedPercent": 0, "remainingLabel": "計測待機", "resetAtLabel": "--"},
    ]

    return {
        "selectedProviderFilter": None,
        "selectedRepoFilter": "すべてのリポジトリ",
        "activeSessionId": chosen_id,
        "sessions": sessions,
        "usages": usages,
        "usageExpanded": False,
        "bridgeConnected": True,
        "magnetStatusText": "右スナップ待機中",
    }


def enqueue_deck_dispatch(root: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """左パネルからの1セッション入力を安全にトピック配下へ記録する。"""
    slug = str(payload.get("topicSlug") or "").strip()
    prompt = str(payload.get("prompt") or "").strip()
    mode = str(payload.get("mode") or "設計").strip()
    providers = payload.get("providers") or []
    if not slug or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in slug):
        return {"ok": False, "message": "不正な topicSlug です"}
    if not prompt:
        return {"ok": False, "message": "prompt が空です"}
    if not isinstance(providers, list) or not providers:
        return {"ok": False, "message": "送信先プロバイダが未指定です"}

    queue_dir = root / "minutes" / slug / "scratch"
    queue_dir.mkdir(parents=True, exist_ok=True)
    queue_path = queue_dir / "deck_dispatch_queue.json"
    lock_path = queue_dir / ".deck_dispatch.lock"

    plan = build_role_packets(
        topic_slug=slug,
        prompt=prompt,
        mode_name=mode,
        providers=[str(p) for p in providers],
        repos=[root.name],
    )
    entry = {
        "queued_at": datetime.now(timezone.utc).isoformat(),
        "topic_slug": slug,
        "mode": plan["mode_label"],
        "pstack_flow": plan["pstack_flow"],
        "require_decision_gate": plan["require_decision_gate"],
        "require_ael_check": plan["require_ael_check"],
        "prompt": prompt,
        "providers": [str(p) for p in providers],
        "role_packets": plan["packets"],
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

    return {"ok": True, "message": f"{len(providers)}席向けの依頼をキューへ記録しました"}


def make_handler(root: Path) -> type[BaseHTTPRequestHandler]:
    class DeckBridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            if self.path == "/api/health":
                self._send_json(200, {"ok": True, "root": str(root)})
                return
            if self.path.startswith("/api/state"):
                self._send_json(200, build_deck_state(root))
                return
            self._send_json(404, {"ok": False, "message": "not found"})

        def do_POST(self) -> None:
            if self.path != "/api/dispatch":
                self._send_json(404, {"ok": False, "message": "not found"})
                return
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > 256 * 1024:
                self._send_json(400, {"ok": False, "message": "invalid payload size"})
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._send_json(400, {"ok": False, "message": "invalid json"})
                return
            result = enqueue_deck_dispatch(root, payload if isinstance(payload, dict) else {})
            self._send_json(200 if result["ok"] else 400, result)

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
