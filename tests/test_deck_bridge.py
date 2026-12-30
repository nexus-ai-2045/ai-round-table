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


def test_review_fixes_mixed_ael_window_hint_and_ledger_dirty_409(tmp_path: Path, monkeypatch) -> None:
    import time
    from roundtable import deck_bridge
    from roundtable.roundtable_os import create_topic_workspace

    # 1) 混在 repo_specs ([pathあり, path=None]) が passed ではなく incomplete を返すこと
    repo_ok = tmp_path / "repo-ok"
    repo_ok.mkdir()
    monkeypatch.setattr(
        deck_bridge,
        "check_multi_repo_ael",
        lambda specs: {
            "status": "incomplete" if any(not s.get("path") for s in specs) else "passed",
            "detail": "mock",
            "repos": specs,
        },
    )
    deck_bridge._AEL_CACHE.clear()
    deck_bridge._AEL_REFRESHING.clear()
    specs = [{"name": "repo-ok", "path": str(repo_ok)}, {"name": "repo-none", "path": None}]
    deck_bridge._get_cached_multi_ael_status(tmp_path, specs)
    deadline = time.monotonic() + 2.0
    result = {}
    while time.monotonic() < deadline:
        result = deck_bridge._get_cached_multi_ael_status(tmp_path, specs)
        if result.get("status") != "checking":
            break
        time.sleep(0.02)
    assert result["status"] == "incomplete"

    # 単一 root の dirty=True が passed_dirty へ正規化されること
    assert deck_bridge._normalize_single_ael_result({"status": "passed", "dirty": True})["status"] == "passed_dirty"

    # 2) window_hint が /api/state に投影され、repoName がトピック対象リポになること
    # 3) 外部編集による LedgerDirtyError が 409 JSON で返ること
    root = tmp_path / "managed-root"
    create_topic_workspace(
        root,
        slug="review-fix-topic",
        title="レビュー修正検証",
        repos=["product-repo"],
        providers=["codex"],
    )
    token = "tok-review-fix"
    server = deck_bridge.create_server(root, host="127.0.0.1", port=0, auth_token=token)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        bind_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/bind-seat",
            data=json.dumps({
                "topicSlug": "review-fix-topic",
                "provider": "codex",
                "threadRef": "11111111-2222-3333-4444-555555555555",
                "windowHint": "custom-hint-xyz",
            }).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        with urllib.request.urlopen(bind_req, timeout=2) as resp:
            assert resp.status == 200

        state_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/state?active_slug=review-fix-topic",
            headers=_auth_headers(token),
        )
        with urllib.request.urlopen(state_req, timeout=2) as resp:
            state = json.loads(resp.read().decode("utf-8"))
            seat = state["sessions"][0]["threads"][0]
            assert seat["windowHint"] == "custom-hint-xyz"
            assert seat["repoName"] == "product-repo"

        # journal.json を dispatcher 外で書き換えて dirty 状態を作る
        jp = root / "minutes" / "review-fix-topic" / "journal.json"
        jp.write_text(jp.read_text(encoding="utf-8") + "\n", encoding="utf-8")

        adopt_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/adopt",
            data=json.dumps({
                "topicSlug": "review-fix-topic",
                "text": "new spec",
                "reason": "test dirty",
            }).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        try:
            urllib.request.urlopen(adopt_req, timeout=2)
            assert False, "expected HTTP 409 on LedgerDirtyError"
        except urllib.error.HTTPError as exc:
            assert exc.code == 409
            body = json.loads(exc.read().decode("utf-8"))
            assert body["ok"] is False
    finally:
        server.shutdown()
        server.server_close()


def test_wave4_dispatch_delivery_unknown_topic_detail_and_whitespace_repos(tmp_path: Path, monkeypatch) -> None:
    from roundtable import deck_bridge
    from roundtable.journal import Journal
    from roundtable.paths import ensure_topic
    from roundtable.roundtable_os import adopt_spec, create_topic_workspace, prepare_worktree_handoff, record_learning
    from roundtable.seat_adapters import AdapterHealth, AdapterRegistry, DeliveryUnknownError, UsageHint

    class _UnknownLiveAdapter:
        provider = "claude"
        tier = 1
        capabilities = frozenset({"send"})

        def health(self) -> AdapterHealth:
            return AdapterHealth("claude", 1, True, "claude-socket", "ok")

        def usage_status(self) -> UsageHint:
            return UsageHint("claude", None, "未取得", "--", "test")

        def dispatch(self, *, invocation_id, topic_slug, instruction, dry_run=True, thread_ref=None):
            raise DeliveryUnknownError("socket dropped")

    root = tmp_path / "wave4-root"
    create_topic_workspace(root, slug="w4-topic", title="Wave4検証", repos=["repo-a"], providers=["claude"])
    live = {"topicSlug": "w4-topic", "prompt": "テスト実送信", "providers": ["claude"], "dryRun": False}
    live["reviewedDigest"] = deck_bridge.preview_deck_dispatch(root, live)["reviewedDigest"]
    res = deck_bridge.enqueue_deck_dispatch(
        root,
        live,
        registry=AdapterRegistry(adapters={"claude": _UnknownLiveAdapter()}),
    )
    assert res["ok"] is True
    assert res["deliveryUnknownCount"] == 1

    # journal.json へ delivery-unknown が即 commit され、送達確認ゲートが起動し LedgerDirtyError も出ないこと
    Journal.load(ensure_topic(root, "w4-topic"))
    state = deck_bridge.build_deck_state(root, active_slug="w4-topic")
    assert state["sessions"][0]["deliveryGateReason"] is not None

    # /api/adopt で dirty=True が passed_dirty へ正規化されること
    monkeypatch.setattr(deck_bridge, "check_ael_spec", lambda _p: {"status": "passed", "dirty": True, "detail": "ok"})
    adopt_spec(root, "w4-topic", text="Spec v1", reason="理由")
    prepare_worktree_handoff(
        root, "w4-topic", target_repo="repo-a", worktree_branch="feat/a",
        provider="codex", allowed_scope="**", acceptance_criteria=["pytest"],
    )
    adopt_spec(root, "w4-topic", text="Spec v2", reason="更新")
    record_learning(root, "w4-topic", card_id="lc-w4", title="形式検証", status="understood", memo="BFS確認")

    detail = deck_bridge.build_topic_detail(root, "w4-topic")
    assert detail["ok"] is True
    assert detail["latestSpecVersion"] == "v2"
    assert "Spec v2" in detail["latestSpecMarkdown"]
    assert len(detail["handoffs"]) == 1
    assert detail["handoffs"][0]["stale"] is True
    assert detail["learningCards"][0]["cardId"] == "lc-w4"

    # journal.json の repos が空白のみ配列でも IndexError にならないこと
    jp = root / "minutes" / "w4-topic" / "journal.json"
    jdata = json.loads(jp.read_text(encoding="utf-8"))
    jdata["repos"] = ["   ", ""]
    jp.write_text(json.dumps(jdata, ensure_ascii=False), encoding="utf-8")
    ws_state = deck_bridge.build_deck_state(root, active_slug="w4-topic")
    assert ws_state["sessions"][0]["repos"] == [root.name]
    assert ws_state["sessions"][0]["threads"][0]["repoName"] == root.name

    # HTTP /api/topic-detail & /api/adopt の passed_dirty 正規化
    root2 = tmp_path / "wave4-http"
    create_topic_workspace(root2, slug="w4-http", title="Wave4 HTTP", repos=["repo-a"], providers=["codex"])
    token = "tok-w4"
    server = deck_bridge.create_server(root2, host="127.0.0.1", port=0, auth_token=token)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        adopt_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/adopt",
            data=json.dumps({"topicSlug": "w4-http", "text": "S1", "reason": "R1"}).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        with urllib.request.urlopen(adopt_req, timeout=2) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            assert body["ael"]["status"] == "passed_dirty"

        detail_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/topic-detail?slug=w4-http",
            headers=_auth_headers(token),
        )
        with urllib.request.urlopen(detail_req, timeout=2) as resp:
            dbody = json.loads(resp.read().decode("utf-8"))
            assert dbody["ok"] is True
            assert dbody["latestSpecVersion"] == "v1"
    finally:
        server.shutdown()
        server.server_close()


def test_wave5_memory_consensus_conflicts_questions_and_ideas_endpoints(tmp_path: Path) -> None:
    from roundtable import deck_bridge
    from roundtable.roundtable_os import create_topic_workspace

    root = tmp_path.resolve() / "wave5-http"
    create_topic_workspace(root, slug="w5-topic", title="Wave5 記憶と合議", repos=["repo-a"], providers=["claude", "codex", "grok"])
    token = "tok-w5"
    server = deck_bridge.create_server(root, host="127.0.0.1", port=0, auth_token=token)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    def _get(path: str):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=_auth_headers(token))
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def _post(path: str, payload: dict):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    try:
        # 1. 未認証ガードが新エンドポイントでも効くこと
        unauth = urllib.request.Request(f"http://127.0.0.1:{port}/api/memory/search?q=test")
        try:
            urllib.request.urlopen(unauth, timeout=2)
            assert False, "expected 401"
        except urllib.error.HTTPError as exc:
            assert exc.code == 401

        # 2. AI プロファイル取得
        st, prof = _get("/api/ai-profiles")
        assert st == 200 and prof["ok"] is True
        assert any(p["provider"] == "codex" and p["shortBadge"] == "堅牢実装" for p in prof["profiles"])

        # 3. blocking 名指し質問で自動進行が止まり、回答後に解除されること
        st, qres = _post("/api/questions/ask", {
            "topicSlug": "w5-topic",
            "fromActorType": "ai",
            "fromActorId": "claude",
            "toActorId": "codex",
            "questionText": "境界テストの網羅度は十分か？",
            "blocking": True,
        })
        assert st == 200
        qid = qres["question"]["questionId"]

        ops = [
            {"seatId": "s-claude", "provider": "claude", "summary": "同意します", "stance": "agree"},
            {"seatId": "s-codex", "provider": "codex", "summary": "問題なし 承認", "stance": "agree"},
        ]
        st, c_blocked = _post("/api/consensus/evaluate", {
            "topicSlug": "w5-topic",
            "opinions": ops,
            "allowAutoAdopt": True,
        })
        assert st == 200
        assert c_blocked["consensus"]["stage"] == "awaiting_answers"
        assert c_blocked["consensus"]["autoProceed"] is False
        assert c_blocked["autoDecision"] is None

        # relay-round に未回答質問が自動注入されること
        st, rel = _post("/api/relay-round", {
            "topicSlug": "w5-topic",
            "focusPrompt": "質問回答を回収",
            "providers": ["codex"],
        })
        assert st == 200
        assert "境界テストの網羅度は十分か？" in rel["relay"]["packets"][0]["instruction"]

        st, ans = _post("/api/questions/answer", {
            "questionId": qid,
            "answerText": "86件パスで網羅確認済み",
            "answeredByType": "ai",
            "answeredById": "codex",
        })
        assert st == 200 and ans["question"]["status"] == "answered"

        st, c_auto = _post("/api/consensus/evaluate", {
            "topicSlug": "w5-topic",
            "opinions": ops,
            "allowAutoAdopt": True,
        })
        assert st == 200
        assert c_auto["consensus"]["autoProceed"] is True
        assert c_auto["autoDecision"]["decisionKind"] == "unanimous_auto"

        # 4. 対立カード + 試作ベンチマーク比較 + 解決
        st, conf = _post("/api/conflicts/open", {
            "topicSlug": "w5-topic",
            "title": "記憶検索方式",
            "conflictKind": "design",
            "positions": ops,
        })
        cid = conf["conflict"]["conflictId"]
        _post("/api/conflicts/prototype", {
            "conflictId": cid, "protoId": "a", "label": "FTSのみ", "owner": "grok", "passed": False, "score": 60, "latencyMs": 5.0,
        })
        st, p2 = _post("/api/conflicts/prototype", {
            "conflictId": cid, "protoId": "b", "label": "FTS+LIKE", "owner": "claude", "passed": True, "score": 95, "latencyMs": 11.0,
        })
        assert p2["ranking"]["winner"]["id"] == "b"
        st, res_c = _post("/api/conflicts/resolve", {
            "conflictId": cid,
            "strategy": "prototype_win",
            "winnerId": "b",
            "rationale": "日本語部分一致テスト通過が案Bのみ",
            "decidedByType": "system",
            "decidedById": "consensus",
        })
        assert st == 200 and res_c["conflict"]["status"] == "resolved"

        # 5. アイデア登録 -> 新規トピック昇格 -> Sleep統合 -> 日本語検索 -> topic-detail 投影
        st, idea = _post("/api/ideas/record", {
            "topicSlug": "w5-topic",
            "actorType": "ai",
            "actorId": "grok",
            "provider": "grok",
            "title": "自動ベンチマーク生成",
            "detail": "対立カード作成時に3案ベンチマーク雛形を生成する",
            "impactScore": 5,
        })
        iid = idea["idea"]["ideaId"]
        st, promo = _post("/api/ideas/promote", {
            "ideaId": iid,
            "newTopicSlug": "w5-promoted",
            "newTopicTitle": "自動ベンチマーク生成",
        })
        assert st == 200 and promo["idea"]["status"] == "promoted"

        st, cons = _post("/api/memory/consolidate", {})
        assert st == 200 and cons["totalDecisions"] >= 2

        st, hits = _get("/api/memory/search?q=%E6%97%A5%E6%9C%AC%E8%AA%9E")
        assert st == 200 and len(hits["items"]) >= 1

        st, detail = _get("/api/topic-detail?slug=w5-topic")
        assert st == 200
        assert "memory" in detail and "consensus" in detail and "statechartMermaid" in detail
        assert detail["memory"]["actorCounts"]["ai"] >= 1
        assert len(detail["memory"]["decisions"]) == 2
        by_kind = {d["decisionKind"]: d for d in detail["memory"]["decisions"]}
        assert by_kind["unanimous_auto"]["decidedByType"] == "system"
        assert "spec_adopt" not in by_kind
        assert len(detail["memory"]["conflicts"]) == 1
        assert len(detail["memory"]["questions"]) == 1
        assert len(detail["memory"]["ideas"]) == 1

        # 6. 不正 ideaId 昇格で孤児トピックが作られないこと + 既昇格 idea の再昇格拒否
        orphan_slug = "w5-should-not-exist"
        for bad_idea in ("missing-idea-id", iid):
            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/ideas/promote",
                data=json.dumps({"ideaId": bad_idea, "newTopicSlug": orphan_slug, "newTopicTitle": "orphan"}).encode("utf-8"),
                headers=_auth_headers(token, json_body=True),
                method="POST",
            )
            try:
                urllib.request.urlopen(bad_req, timeout=2)
                assert False, f"expected 400 for {bad_idea}"
            except urllib.error.HTTPError as exc:
                assert exc.code == 400
        assert not (root / "minutes" / orphan_slug).exists()

        # 7. 不正JSON型・NaN・bool が HTTP 400 で返ること（クラッシュしない）
        for path, bad_payload in [
            ("/api/conflicts/prototype", {"conflictId": cid, "protoId": "bad", "score": [1], "passed": True}),
            ("/api/conflicts/prototype", {"conflictId": cid, "protoId": "bad", "score": "NaN", "passed": True}),
            ("/api/ideas/record", {"topicSlug": "w5-topic", "title": "bad", "impactScore": {"a": 1}}),
            ("/api/ideas/record", {"topicSlug": "w5-topic", "title": "bad2", "impactScore": True}),
        ]:
            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=json.dumps(bad_payload).encode("utf-8"),
                headers=_auth_headers(token, json_body=True),
                method="POST",
            )
            try:
                urllib.request.urlopen(bad_req, timeout=2)
                assert False, f"expected 400 for {path} {bad_payload}"
            except urllib.error.HTTPError as exc:
                assert exc.code == 400
    finally:
        server.shutdown()
        server.server_close()


def test_wave5_collect_extracts_multiline_signals_from_raw_excerpt(tmp_path: Path, monkeypatch) -> None:
    from roundtable import deck_bridge, memory_db
    from roundtable.roundtable_os import create_topic_workspace

    root = tmp_path.resolve() / "w5-collect"
    create_topic_workspace(root, slug="w5-sig", title="シグナル抽出", repos=["repo-a"], providers=["claude", "codex"])
    raw_multiline = (
        "設計方針には同意します。\n"
        "[BLOCKING] @codex: 排他ロックの再入境界を確認してください\n"
        "改善案: 合議結果を自動で比較表に出す\n"
    )
    monkeypatch.setattr(
        deck_bridge,
        "collect_topic_responses",
        lambda _root, slug: {
            "topicSlug": slug,
            "collected": [{
                "seatId": "seat-claude",
                "provider": "claude",
                "summary": " ".join(raw_multiline.splitlines()),
                "rawExcerpt": raw_multiline,
            }],
            "differences": [],
        },
    )
    token = "tok-sig"
    server = deck_bridge.create_server(root, host="127.0.0.1", port=0, auth_token=token)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/collect",
            data=json.dumps({"topicSlug": "w5-sig"}).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            assert body["ok"] is True
            assert body["extractedQuestions"] == 1
            assert body["extractedIdeas"] == 1
        bundle = memory_db.get_topic_memory_bundle(root, "w5-sig")
        assert len(bundle["questions"]) == 1 and bundle["questions"][0]["blocking"] is True
        assert len(bundle["ideas"]) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_wave7_profiles_tldr_handoff_prompt_and_impl_result(tmp_path: Path, monkeypatch) -> None:
    from roundtable import ai_profiles, deck_bridge
    from roundtable.filelock import LockTimeout
    from roundtable.roundtable_os import adopt_spec, create_topic_workspace

    # 1. 新プロバイダと Grok Bot 分離
    profs = {p["provider"]: p for p in ai_profiles.list_profiles()}
    assert profs["grok"]["displayName"] == "Grok Bot"
    for extra in ("devin", "muse", "hermes", "q"):
        assert extra in profs

    # 2. collected_opinions に tldr と suggestedSpecDraft が投影される
    root = tmp_path.resolve() / "w7-root"
    create_topic_workspace(root, slug="w7-topic", title="Wave7 テスト", repos=["ai-round-table"], providers=["antigravity", "claude", "codex", "grok"])
    collected_path = root / "minutes" / "w7-topic" / "scratch" / "collected_opinions.json"
    collected_path.parent.mkdir(parents=True, exist_ok=True)
    collected_path.write_text(
        json.dumps({
            "topicSlug": "w7-topic",
            "collected": [
                {
                    "seatId": "rt/w7-topic/claude",
                    "provider": "claude",
                    "tldr": "Bearer 認証と台帳統一",
                    "summary": "Bearer 認証と ledger.commit 統一を推奨します。",
                    "keyPoints": ["Origin 拒否"],
                },
                {
                    "seatId": "rt/w7-topic/codex",
                    "provider": "codex",
                    "tldr": "1クリック統合を採用",
                    "summary": "全席の要点を1クリックで下書き化します。",
                    "keyPoints": ["対象席を明示"],
                },
            ],
            "differences": [],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    state = deck_bridge.build_deck_state(root, active_slug="w7-topic")
    sess = state["sessions"][0]
    assert "Bearer 認証と台帳統一" in sess["suggestedSpecDraft"]
    assert "1クリック統合を採用" in sess["suggestedSpecDraft"]
    assert "claude" in sess["suggestedReasonDraft"] and "codex" in sess["suggestedReasonDraft"]
    by_prov = {t["provider"]: t for t in sess["threads"]}
    assert by_prov["claude"]["tldr"] == "Bearer 認証と台帳統一"

    # 3. handoffPrompt 返却と impl-result 記録＋バリデーション
    adopt_spec(root, "w7-topic", text="Wave7 仕様", reason="検証用")
    token = "tok-w7"
    server = deck_bridge.create_server(root, host="127.0.0.1", port=0, auth_token=token)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/handoff-impl",
            data=json.dumps({
                "topicSlug": "w7-topic",
                "targetRepo": "ai-round-table",
                "worktreeBranch": "feat/w7-devin",
                "provider": "devin",
                "allowedScope": "roundtable/**",
            }).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            hbody = json.loads(resp.read().decode("utf-8"))
        assert hbody["ok"] is True
        assert "feat/w7-devin" in hbody["handoffPrompt"]
        assert "devin" in hbody["handoffPrompt"]
        hid = hbody["handoff"]["id"]

        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/impl-result",
            data=json.dumps({"topicSlug": "w7-topic", "handoffId": hid, "summary": ""}).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=3)
            assert False, "expected 400 for empty summary"
        except urllib.error.HTTPError as exc:
            assert exc.code == 400

        res_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/impl-result",
            data=json.dumps({
                "topicSlug": "w7-topic",
                "handoffId": hid,
                "summary": "Devin で実装完了",
                "evidence": "pytest ok",
                "commitSha": "deadbeef",
            }).encode("utf-8"),
            headers=_auth_headers(token, json_body=True),
            method="POST",
        )
        with urllib.request.urlopen(res_req, timeout=3) as resp:
            rbody = json.loads(resp.read().decode("utf-8"))
        assert rbody["ok"] is True
        assert rbody["result"]["commit_sha"] == "deadbeef"

        detail_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/topic-detail?slug=w7-topic",
            headers=_auth_headers(token),
        )
        with urllib.request.urlopen(detail_req, timeout=3) as resp:
            dbody = json.loads(resp.read().decode("utf-8"))
        assert len(dbody["implResults"]) == 1
        assert dbody["implResults"][0]["summary"] == "Devin で実装完了"

        # 4. GET /api/state の LockTimeout -> 409
        def _raise_lock(*_args, **_kwargs):
            raise LockTimeout("busy")

        monkeypatch.setattr(deck_bridge, "build_deck_state", _raise_lock)
        state_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/state",
            headers=_auth_headers(token),
        )
        try:
            urllib.request.urlopen(state_req, timeout=3)
            assert False, "expected 409 on LockTimeout"
        except urllib.error.HTTPError as exc:
            assert exc.code == 409
    finally:
        server.shutdown()
        server.server_close()


def test_duplicate_live_content_rejected_even_with_new_idempotency_key(tmp_path: Path) -> None:
    from roundtable import deck_bridge
    from roundtable.roundtable_os import build_relay_packets, create_topic_workspace
    from roundtable.seat_adapters import AdapterHealth, AdapterRegistry, DispatchReceipt

    sent_calls: list[str] = []

    class _DeliveredStub:
        provider = "codex"
        tier = 1
        capabilities = frozenset({"send"})

        def health(self) -> AdapterHealth:
            return AdapterHealth("codex", 1, True, "stub", "ok")

        def usage_status(self):
            raise NotImplementedError

        def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True, thread_ref: str | None = None) -> DispatchReceipt:
            if not dry_run:
                sent_calls.append(invocation_id)
            return DispatchReceipt(invocation_id=invocation_id, provider="codex", transport="stub", tier=1, status="delivered" if not dry_run else "queued_manual", detail="ok")

    root = tmp_path.resolve() / "dup-root"
    create_topic_workspace(root, slug="dup-topic", title="二重送信防止", repos=["ai-round-table"], providers=["codex"])
    reg = AdapterRegistry(adapters={"codex": _DeliveredStub()})
    base_payload = {"topicSlug": "dup-topic", "mode": "設計", "prompt": "同じ質問を送る", "providers": ["codex"], "dryRun": False}
    shown = deck_bridge.preview_deck_dispatch(root, base_payload)
    assert shown["ok"] is True

    first = deck_bridge.enqueue_deck_dispatch(
        root,
        {**base_payload, "idempotencyKey": "ui-click-1", "reviewedDigest": shown["reviewedDigest"]},
        registry=reg,
    )
    assert first["ok"] is True
    assert len(sent_calls) == 1

    # 別 idempotencyKey でも同一ラウンド・同一宛先・同一本文の実送信は 409 で拒否
    second = deck_bridge.enqueue_deck_dispatch(
        root,
        {**base_payload, "idempotencyKey": "ui-click-2", "reviewedDigest": shown["reviewedDigest"]},
        registry=reg,
    )
    assert second["ok"] is False
    assert second.get("status_code") == 409
    assert len(sent_calls) == 1

    # 次ラウンドへ進めた後は同じ本文でも新しいラウンドとして送信可能
    build_relay_packets(root, "dup-topic", focus_prompt="次ラウンドへ進行", target_providers=["codex"])
    third = deck_bridge.enqueue_deck_dispatch(
        root,
        {**base_payload, "idempotencyKey": "ui-click-3", "reviewedDigest": shown["reviewedDigest"]},
        registry=reg,
    )
    assert third["ok"] is True
    assert len(sent_calls) == 2


def test_outside_tamper_on_seats_or_minutes_blocks_deck_dispatch(tmp_path: Path) -> None:
    import pytest
    from roundtable import deck_bridge
    from roundtable.ledger import LedgerDirtyError
    from roundtable.roundtable_os import create_topic_workspace
    from roundtable.seat_adapters import AdapterHealth, AdapterRegistry, DispatchReceipt

    sent_calls: list[str] = []

    class _SpyAdapter:
        provider = "codex"
        tier = 1
        capabilities = frozenset({"send"})

        def health(self) -> AdapterHealth:
            return AdapterHealth("codex", 1, True, "stub", "ok")

        def usage_status(self):
            raise NotImplementedError

        def dispatch(self, *, invocation_id: str, **kwargs) -> DispatchReceipt:
            sent_calls.append(invocation_id)
            return DispatchReceipt(invocation_id=invocation_id, provider="codex", transport="stub", tier=1, status="delivered", detail="ok")

    for target_file in ("seats.json", "minutes.md"):
        root = tmp_path.resolve() / f"tamper-{target_file}"
        create_topic_workspace(root, slug="t-slug", title="改ざん検査", repos=["ai-round-table"], providers=["codex"])
        reg = AdapterRegistry(adapters={"codex": _SpyAdapter()})
        payload = {"topicSlug": "t-slug", "mode": "設計", "prompt": "検査", "providers": ["codex"], "dryRun": False}
        shown = deck_bridge.preview_deck_dispatch(root, payload)

        p = root / "minutes" / "t-slug" / target_file
        if target_file == "seats.json":
            data = json.loads(p.read_text(encoding="utf-8"))
            data["rt/t-slug/codex"]["thread_ref"] = "11111111-2222-3333-4444-555555555555"
            p.write_text(json.dumps(data), encoding="utf-8")
        else:
            p.write_text(p.read_text(encoding="utf-8") + "\n改ざん追記\n", encoding="utf-8")

        with pytest.raises(LedgerDirtyError):
            deck_bridge.enqueue_deck_dispatch(
                root,
                {**payload, "reviewedDigest": shown["reviewedDigest"]},
                registry=reg,
            )
        assert sent_calls == []


def test_topic_detail_and_state_cache_invalidate_on_memory_and_topic_mutations(tmp_path: Path) -> None:
    from roundtable import deck_bridge, memory_db
    from roundtable.roundtable_os import adopt_spec, create_topic_workspace
    from roundtable.seat_adapters import AdapterRegistry

    root = tmp_path.resolve() / "cache-inv-root"
    create_topic_workspace(root, slug="c-topic", title="キャッシュ無効化", repos=["ai-round-table"], providers=["claude", "codex"])
    reg = AdapterRegistry(adapters={})

    st1 = deck_bridge.build_deck_state(root, active_slug="c-topic", registry=reg)
    d1 = deck_bridge.build_topic_detail(root, "c-topic")
    assert st1["sessions"][0]["latestSpecVersion"] is None
    assert d1["latestSpecVersion"] is None
    assert len(d1["memory"]["questions"]) == 0

    # 返却辞書を呼び出し側が破壊してもキャッシュ内部が汚染されないこと
    d1["handoffs"].append({"id": "mutated"})
    d1_again = deck_bridge.build_topic_detail(root, "c-topic")
    assert d1_again["handoffs"] == []

    # journal.json を触らない memory.sqlite3 単独更新でも即座にキャッシュ無効化されること
    memory_db.ask_targeted_question(
        root,
        topic_slug="c-topic",
        from_actor_type="human",
        from_actor_id="chair",
        to_actor_id="codex",
        question_text="キャッシュ更新が見えるか",
        blocking=True,
    )
    d2 = deck_bridge.build_topic_detail(root, "c-topic")
    assert len(d2["memory"]["questions"]) == 1
    assert d2["consensus"]["stage"] == "awaiting_answers"

    # Spec 採用後に build_deck_state と build_topic_detail の両方が v1 へ更新されること
    adopt_spec(root, "c-topic", text="採用仕様 v1", reason="検証")
    st3 = deck_bridge.build_deck_state(root, active_slug="c-topic", registry=reg)
    d3 = deck_bridge.build_topic_detail(root, "c-topic")
    assert st3["sessions"][0]["latestSpecVersion"] == "v1"
    assert d3["latestSpecVersion"] == "v1"
    assert "採用仕様 v1" in d3["latestSpecMarkdown"]
