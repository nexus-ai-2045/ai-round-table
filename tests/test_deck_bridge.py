from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from roundtable.deck_bridge import build_deck_state, create_server


def _seed_topic(root: Path, slug: str) -> None:
    tdir = root / "minutes" / slug
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "minutes.md").write_text("# 議題\nテスト\n", encoding="utf-8")
    (tdir / "seats.json").write_text(
        json.dumps({
            "codex": {"participant": "codex", "title": "Codex 実装席", "transport": "codex-queue"},
            "claude": {"participant": "claude", "title": "Claude 設計席", "transport": "claude-socket"},
        }),
        encoding="utf-8",
    )
    (tdir / "journal.json").write_text(
        json.dumps({
            "round": 1,
            "invocations": {
                "inv-1": {"participant": "codex", "round": 1, "state": "delivered"},
                "inv-2": {"participant": "claude", "round": 1, "state": "merged"},
            },
        }),
        encoding="utf-8",
    )


def test_build_deck_state_projects_existing_topic(tmp_path: Path) -> None:
    _seed_topic(tmp_path, "deck-test")
    state = build_deck_state(tmp_path)
    assert state["bridgeConnected"] is True
    assert len(state["sessions"]) == 1
    session = state["sessions"][0]
    assert session["slug"] == "deck-test"
    assert session["phaseLabel"] == "1席 稼働中"
    by_provider = {t["provider"]: t for t in session["threads"]}
    assert by_provider["codex"]["status"] == "running"
    assert by_provider["claude"]["status"] == "done"


def test_deck_bridge_http_roundtrip(tmp_path: Path) -> None:
    _seed_topic(tmp_path, "deck-http")
    server = create_server(tmp_path, host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["sessions"][0]["slug"] == "deck-http"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/dispatch",
            data=json.dumps({
                "topicSlug": "deck-http",
                "mode": "設計",
                "prompt": "マグネットUIの設計案を各自出して",
                "providers": ["antigravity", "claude", "codex"],
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2) as resp:
            assert resp.status == 200
            res = json.loads(resp.read().decode("utf-8"))
            assert res["ok"] is True

        queue_file = tmp_path / "minutes" / "deck-http" / "scratch" / "deck_dispatch_queue.json"
        queued = json.loads(queue_file.read_text(encoding="utf-8"))
        assert len(queued) == 1
        assert queued[0]["providers"] == ["antigravity", "claude", "codex"]

        # トピック配下にロックファイルを残さず <root>/.locks/<slug>/ へ分離する契約 (解放時にファイル自体は unlink)
        assert not (tmp_path / "minutes" / "deck-http" / "scratch" / ".deck_dispatch.lock").exists()
        assert (tmp_path / ".locks" / "deck-http").is_dir()

        # /api/health はローカル絶対パスを返さない
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as resp:
            health = json.loads(resp.read().decode("utf-8"))
            assert health["ok"] is True
            assert "root" not in health

        # 不正 slug (大文字 / アンダースコア) は 400 で拒否
        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/dispatch",
            data=json.dumps({
                "topicSlug": "Bad_Slug",
                "prompt": "test",
                "providers": ["codex"],
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=2)
            assert False, "expected HTTPError 400 for invalid slug"
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
    finally:
        server.shutdown()
        server.server_close()
