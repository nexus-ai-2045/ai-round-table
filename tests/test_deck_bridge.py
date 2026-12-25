from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from roundtable.deck_bridge import build_deck_state, create_server


def _auth_headers(token: str, *, json_body: bool = False) -> dict[str, str]:
    headers = {"X-Roundtable-Token": token}
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _seed_topic(root: Path, slug: str, *, states: dict[str, str] | None = None) -> None:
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
    st = states or {"codex": "delivered", "claude": "merged"}
    (tdir / "journal.json").write_text(
        json.dumps({
            "round": 1,
            "repos": ["ai-round-table", "nexus_ai"],
            "invocations": {
                "inv-1": {"participant": "codex", "round": 1, "state": st["codex"]},
                "inv-2": {"participant": "claude", "round": 1, "state": st["claude"]},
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
    assert session["repos"] == ["ai-round-table", "nexus_ai"]
    assert session["phaseLabel"] == "1席 稼働中"
    assert session["deliveryGateReason"] is None
    assert session["adoptGateReady"] is True
    by_provider = {t["provider"]: t for t in session["threads"]}
    assert by_provider["codex"]["status"] == "running"
    assert by_provider["claude"]["status"] == "done"


def test_build_deck_state_separates_delivery_and_adopt_gates(tmp_path: Path) -> None:
    _seed_topic(tmp_path, "gate-unknown", states={"codex": "delivery-unknown", "claude": "prepared"})
    s1 = build_deck_state(tmp_path)["sessions"][0]
    assert s1["deliveryGateReason"] is not None
    assert s1["adoptGateReady"] is False

    root2 = tmp_path / "r2"
    _seed_topic(root2, "gate-validated", states={"codex": "validated", "claude": "validated"})
    s2 = build_deck_state(root2)["sessions"][0]
    assert s2["deliveryGateReason"] is None
    assert s2["adoptGateReady"] is True


def test_deck_bridge_http_roundtrip(tmp_path: Path) -> None:
    _seed_topic(tmp_path, "deck-http")
    token = "test-secret-token-123"
    server = create_server(tmp_path, host="127.0.0.1", port=0, auth_token=token)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # 認証なし /api/state は 401
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2)
            assert False, "expected 401 without token"
        except urllib.error.HTTPError as exc:
            assert exc.code == 401

        req_state = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/state",
            headers=_auth_headers(token),
        )
        with urllib.request.urlopen(req_state, timeout=2) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["sessions"][0]["slug"] == "deck-http"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/dispatch",
            data=json.dumps({
                "topicSlug": "deck-http",
                "mode": "設計",
                "prompt": "マグネットUIの設計案を各自出して",
                "providers": ["antigravity", "claude", "codex", "chrome"],
            }).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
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

        # トピック配下にロックファイルを残さず <root>/.locks/<slug>/ へ分離する契約
        assert not (tmp_path / "minutes" / "deck-http" / "scratch" / ".deck_dispatch.lock").exists()
        assert (tmp_path / ".locks" / "deck-http").is_dir()

        # CSRF 対策: Origin 付き / text/plain / 不正 Host / 誤トークンを拒否
        for label, headers, expected_code in [
            ("origin", {**_auth_headers(token, json_body=True), "Origin": "https://evil.example"}, 403),
            ("text_plain", {**_auth_headers(token), "Content-Type": "text/plain"}, 415),
            ("bad_token", _auth_headers("wrong-token", json_body=True), 401),
            ("bad_host", {**_auth_headers(token, json_body=True), "Host": "evil.example:8765"}, 403),
        ]:
            attack = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/adopt",
                data=json.dumps({"topicSlug": "deck-http", "text": "x", "reason": "y"}).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                urllib.request.urlopen(attack, timeout=2)
                assert False, f"expected HTTPError {expected_code} for {label}"
            except urllib.error.HTTPError as exc:
                assert exc.code == expected_code, f"{label}: got {exc.code}"

        # /api/health は無認証かつローカル絶対パスを返さない
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as resp:
            health = json.loads(resp.read().decode("utf-8"))
            assert health["ok"] is True
            assert health["authRequired"] is True
            assert "root" not in health

        # 破損キューファイルは fail-closed で上書きせず 500 を返す
        corrupt_payload = "{corrupt-json"
        queue_file.write_text(corrupt_payload, encoding="utf-8")
        corrupt_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/dispatch",
            data=json.dumps({
                "topicSlug": "deck-http",
                "prompt": "overwrite check",
                "providers": ["codex"],
            }).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        try:
            urllib.request.urlopen(corrupt_req, timeout=2)
            assert False, "expected HTTPError 500 on corrupt queue"
        except urllib.error.HTTPError as exc:
            assert exc.code == 500
        assert queue_file.read_text(encoding="utf-8") == corrupt_payload

        # 不正 slug (大文字 / アンダースコア) は 400 で拒否
        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/dispatch",
            data=json.dumps({
                "topicSlug": "Bad_Slug",
                "prompt": "test",
                "providers": ["codex"],
            }).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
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
