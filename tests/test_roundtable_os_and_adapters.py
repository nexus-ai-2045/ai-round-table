from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from roundtable.mcp_bridge import (
    NexusMemoryGraphBridge,
    SqlewSyncBridge,
)
from roundtable.roundtable_os import (
    adopt_spec,
    build_relay_packets,
    create_topic_workspace,
    prepare_worktree_handoff,
    record_evaluation,
    record_impl_result,
    record_learning,
    summarize_topic_os_state,
    validate_opinion_v2,
)
from roundtable.journal import Journal
from roundtable.paths import ensure_topic
from roundtable.seat_adapters import (
    AdapterHealth,
    AdapterRegistry,
    ChatGPTShortcutsAdapter,
    CodexSeatAdapter,
    DeliveryUnknownError,
    PreflightUnavailableError,
    UsageHint,
    parse_agy_usage_tsv,
    parse_claude_rate_limits,
    parse_codex_rate_limits_response,
)


class _FailingPreflightAdapter:
    provider = "broken"
    tier = 1
    capabilities = frozenset({"send"})

    def health(self) -> AdapterHealth:
        return AdapterHealth(self.provider, 1, False, "broken-ipc", "未起動")

    def usage_status(self) -> UsageHint:
        return UsageHint(self.provider, None, "未取得", "--", "test")

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True, thread_ref: str | None = None):
        raise PreflightUnavailableError("process not running")


class _AmbiguousAdapter(_FailingPreflightAdapter):
    provider = "ambiguous"

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True, thread_ref: str | None = None):
        raise DeliveryUnknownError("socket dropped after write")


def test_adapter_safe_fallback_and_no_retry_on_delivery_unknown() -> None:
    reg = AdapterRegistry(adapters={
        "broken": _FailingPreflightAdapter(),
        "ambiguous": _AmbiguousAdapter(),
    })

    # 未送信確定エラーは ManualTier3 へ安全縮退する
    r1 = reg.dispatch_with_safe_fallback(
        provider="broken", invocation_id="inv-1", topic_slug="t1", instruction="hi"
    )
    assert r1.tier == 3
    assert r1.transport == "manual-tier3"
    assert r1.status == "queued_manual"
    assert r1.fallback_from is not None

    # 送達成否が曖昧な場合は絶対に縮退・再送せず delivery-unknown で停止する
    r2 = reg.dispatch_with_safe_fallback(
        provider="ambiguous", invocation_id="inv-2", topic_slug="t1", instruction="hi"
    )
    assert r2.status == "delivery-unknown"
    assert r2.transport != "manual-tier3"


def test_opinion_v2_validation() -> None:
    ok_payload = {
        "invocation_id": "inv-1",
        "participant": "grok",
        "opinion": "テスト意見",
        "claims": [{"claim": "主張", "evidence_type": "source", "evidence": "doc"}],
        "ai_eval": {"strengths": ["速い"], "risks": [], "score_hint": 4.2},
        "learning_cards": [{"title": "Outbox", "why_it_matters": "重要", "explanation": "解説"}],
    }
    assert validate_opinion_v2(ok_payload) == []

    bad = dict(ok_payload, claims=[], ai_eval={"score_hint": 9.9})
    errs = validate_opinion_v2(bad)
    assert len(errs) >= 2


def test_roundtable_os_full_lifecycle_and_stale_detection(tmp_path: Path) -> None:
    slug = "os-cycle"
    v1 = adopt_spec(
        tmp_path,
        slug,
        text="左48%パネル＋右折り紙タブ",
        reason="1セッションの視認性が高いため",
        rejected_alternatives=["Electron 1アプリ埋め込み"],
        constraints=["AX権限なし時は前面化へ縮退"],
    )
    assert v1["spec_version"] == "v1"
    assert (tmp_path / "minutes" / slug / "specs" / "spec_v1.md").exists()

    ev = record_evaluation(tmp_path, slug, target_ref=v1["id"], verdict="adopt", satisfaction=5, rationale="明快")
    assert ev["satisfaction"] == 5

    record_learning(tmp_path, slug, card_id="lc-1", title="Outbox分離", status="queued_for_later")
    record_learning(tmp_path, slug, card_id="lc-2", title="AX座標変換", status="understood", memo="左下原点→左上原点")
    assert (tmp_path / "minutes" / slug / "learning_notes.md").exists()

    handoff = prepare_worktree_handoff(
        tmp_path,
        slug,
        target_repo="ai-round-table",
        worktree_branch="feat/deck-v1",
        provider="codex",
        allowed_scope="desktop/RoundtableDeck/**",
        acceptance_criteria=["SELF_TEST_PASSED"],
    )
    assert handoff["spec_version"] == "v1"

    # 実装中に人間が Spec v2 へ改訂したケース → v1 の実装結果は stale=True と検知される
    v2 = adopt_spec(tmp_path, slug, text="左50%＋Chromeプロファイル枠追加", reason="拡張機能活用のため")
    assert v2["spec_version"] == "v2"

    res = record_impl_result(
        tmp_path,
        slug,
        handoff_id=handoff["id"],
        summary="v1 実装完了",
        evidence="pytest 13 passed",
        commit_sha="abc1234",
    )
    assert res["stale"] is True
    assert res["implemented_spec_version"] == "v1"
    assert res["latest_spec_version"] == "v2"

    summary = summarize_topic_os_state(tmp_path, slug)
    assert summary["latest_spec_version"] == "v2"
    assert summary["queued_learning_count"] == 1
    assert summary["stale_results_count"] == 1


def test_mcp_bridges_fail_open() -> None:
    nmg = NexusMemoryGraphBridge(endpoint=None)
    lookup = nmg.search_knowledge("Outbox pattern")
    assert lookup.status == "unavailable"
    assert lookup.hits == []

    sqlew = SqlewSyncBridge(endpoint=None)
    sync = sqlew.sync_decision({"id": "adopt-1", "spec_version": "v1"})
    assert sync["sqlew_sync_status"] == "pending"


def test_codex_sqlite_usage_probe_reads_readonly(tmp_path: Path) -> None:
    db = tmp_path / "logs_2.sqlite"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE logs (id INTEGER PRIMARY KEY, ts INTEGER, target TEXT, feedback_log_body TEXT)")
    conn.execute(
        "INSERT INTO logs (ts, target, feedback_log_body) VALUES (?, ?, ?)",
        (
            1700000000,
            "codex_core::codex",
            "post sampling token usage total_usage_tokens=90000 estimated_token_count=Some(75000) auto_compact_limit=200000 token_limit_reached=false needs_follow_up=false",
        ),
    )
    conn.commit()
    conn.close()

    adapter = CodexSeatAdapter(logs_db_path=db)
    usage = adapter.context_status()
    assert usage.used_percent == 38
    assert usage.source == "codex-sqlite"
    assert usage.metric_kind == "context"
    assert "125k" in usage.remaining_label


def test_create_topic_workspace_and_relay_round(tmp_path: Path) -> None:
    created = create_topic_workspace(
        tmp_path,
        slug="multi-repo-topic",
        title="複数リポ設計議論",
        repos=["ai-round-table", "nexus_ai"],
        providers=["antigravity", "claude", "codex"],
    )
    assert created["slug"] == "multi-repo-topic"
    assert (tmp_path / "minutes" / "multi-repo-topic" / "seats.json").exists()

    relayed = build_relay_packets(
        tmp_path,
        "multi-repo-topic",
        focus_prompt="ClaudeとCodexの差分を1つに絞って",
        target_providers=["claude", "codex"],
        quoted_opinions=[{"provider": "claude", "summary": "外部Git正本を維持"}],
    )
    assert relayed["round"] == 2
    assert len(relayed["packets"]) == 2
    assert "外部Git正本を維持" in relayed["packets"][0]["instruction"]
    # ロックは <root>/.locks/<slug>/ 側に置かれ、トピック配下を汚さない (解放時にファイル自体は unlink)
    assert not (tmp_path / "minutes" / "multi-repo-topic" / ".journal.lock").exists()
    assert (tmp_path / ".locks" / "multi-repo-topic").is_dir()

    # 空 card_id は拒否、同一 card_id の understood 再記録は重複追記しない
    with pytest.raises(ValueError):
        record_learning(tmp_path, "multi-repo-topic", card_id="  ", title="空", status="understood")
    record_learning(tmp_path, "multi-repo-topic", card_id="lc-dup", title="重複防止", status="understood")
    record_learning(tmp_path, "multi-repo-topic", card_id="lc-dup", title="重複防止", status="understood")
    notes = (tmp_path / "minutes" / "multi-repo-topic" / "learning_notes.md").read_text(encoding="utf-8")
    assert notes.count("(`lc-dup`)") == 1


def test_parse_agy_usage_tsv_extracts_5h_remaining_and_reset() -> None:
    sample = (
        "Gemini Models\tWeekly Limit Remaining\t60%\t2026-12-30T10:46:36Z\n"
        "Gemini Models\tFive Hour Limit Remaining\t33%\t2026-12-24T18:10:28Z\n"
        "Claude and GPT models\tWeekly Limit Remaining\t95%\t2026-12-29T06:21:02Z\n"
    )
    now = datetime(2026, 12, 24, 16, 0, 0, tzinfo=timezone.utc)
    usage = parse_agy_usage_tsv(sample, now=now)
    assert usage is not None
    assert usage.used_percent == 67
    assert "33%" in usage.remaining_label
    assert "2h 10m" in usage.reset_at_label
    assert usage.source == "agy-cli"
    assert usage.metric_kind == "quota"
    assert usage.observed_at is not None


def test_optional_usage_and_official_rate_limits_parsers() -> None:
    reg = AdapterRegistry(adapters={
        "antigravity": _FailingPreflightAdapter(),
        "claude": _FailingPreflightAdapter(),
        "codex": _FailingPreflightAdapter(),
        "cursor": _FailingPreflightAdapter(),
        "grok": _FailingPreflightAdapter(),
    })
    rows = reg.list_usage()
    assert all(r["usedPercent"] is None for r in rows)
    assert all(r["metricKind"] == "unknown" for r in rows)

    now = datetime(2026, 12, 26, 1, 0, 0, tzinfo=timezone.utc)
    codex_q = parse_codex_rate_limits_response(
        {
            "rateLimits": {
                "primary": {"usedPercent": 24, "resetsAt": int(now.timestamp()) + 7200},
                "secondary": {"usedPercent": 68, "resetsAt": int(now.timestamp()) + 172800},
            }
        },
        now=now,
    )
    assert codex_q is not None
    assert codex_q.used_percent == 68
    assert codex_q.metric_kind == "quota"
    assert codex_q.source == "codex-app-server"
    assert "32%" in codex_q.remaining_label
    assert parse_codex_rate_limits_response({}, now=now) is None

    claude_q = parse_claude_rate_limits(
        {"rate_limits": {"five_hour": {"used_percentage": 42, "resets_at": int(now.timestamp()) + 3600}}},
        now=now,
    )
    assert claude_q is not None
    assert claude_q.used_percent == 42
    assert claude_q.metric_kind == "quota"
    assert claude_q.source == "claude-statusline"
    assert parse_claude_rate_limits({}, now=now) is None


def test_codex_rpc_probe_reaps_process_on_timeout(monkeypatch) -> None:
    import subprocess
    from roundtable import seat_adapters

    events: list[str] = []

    class _FakeProc:
        def communicate(self, _data: str, timeout: float = 0):
            raise subprocess.TimeoutExpired(cmd=["codex"], timeout=timeout)

        def poll(self):
            return None

        def kill(self):
            events.append("kill")

        def wait(self, timeout: float = 0):
            events.append("wait")
            return 0

    monkeypatch.setattr(seat_adapters.subprocess, "Popen", lambda *a, **kw: _FakeProc())
    adapter = CodexSeatAdapter()
    assert adapter._probe_rate_limits_rpc("/fake/codex") is None
    assert events == ["kill", "wait"]


def test_tier1_live_adapters_handle_success_active_writer_and_unknown(monkeypatch) -> None:
    from roundtable import claude_socket, relay_codex, relay_grok
    from roundtable.relay import DeliveryUnknownError as RelayUnknown, RelayError
    from roundtable.seat_adapters import AcpSeatAdapter, ClaudeSeatAdapter

    tid = "11111111-2222-3333-4444-555555555555"

    # Claude socket live path
    cc = ClaudeSeatAdapter()
    monkeypatch.setattr(cc, "health", lambda: AdapterHealth("claude", 1, True, "claude-socket", "ok"))
    monkeypatch.setattr(claude_socket, "resolve_target", lambda sid: {"session_id": sid, "config_dir": "/tmp/cfg"})
    monkeypatch.setattr(claude_socket, "issue_receipt", lambda *_a, **_k: "/tmp/r.json")
    monkeypatch.setattr(claude_socket, "send", lambda *_a, **_k: {"state": "frame-written"})
    rc = cc.dispatch(invocation_id="deck-1234abcd", topic_slug="t1", instruction="hi", dry_run=False, thread_ref=tid)
    assert rc.status == "delivered"

    # Codex active writer -> PreflightUnavailableError (Tier 3 safe fallback)
    closed: list[str] = []

    class _ActiveWriterRelay:
        def send_existing(self, seat, text):
            raise RelayError("thread/resume: {'code': -32600, 'message': 'already has an active writer'}")

        def close(self):
            closed.append("codex")

    cx = CodexSeatAdapter()
    monkeypatch.setattr(cx, "health", lambda: AdapterHealth("codex", 1, True, "codex-queue", "ok"))
    monkeypatch.setattr(relay_codex, "CodexAppServerRelay", _ActiveWriterRelay)
    with pytest.raises(PreflightUnavailableError, match="編集中"):
        cx.dispatch(invocation_id="inv-cx", topic_slug="t1", instruction="hi", dry_run=False, thread_ref=tid)
    assert closed == ["codex"]

    # Grok unknown delivery -> DeliveryUnknownError (no fallback / no retry)
    class _UnknownGrokRelay:
        def send(self, seat, text):
            raise RelayUnknown("timeout after send")

        def close(self):
            closed.append("grok")

    gk = AcpSeatAdapter("grok", "grok", "/Applications/Grok Bot.app")
    monkeypatch.setattr(gk, "health", lambda: AdapterHealth("grok", 1, True, "grok-acp", "ok"))
    monkeypatch.setattr(relay_grok, "GrokAcpRelay", _UnknownGrokRelay)
    with pytest.raises(DeliveryUnknownError):
        gk.dispatch(invocation_id="inv-gk", topic_slug="t1", instruction="hi", dry_run=False, thread_ref=tid)
    assert closed == ["codex", "grok"]


def test_ledger_interop_no_dirty_error_and_canonical_seats(tmp_path: Path) -> None:
    import json
    from roundtable.roundtable_os import bind_seat_session

    created = create_topic_workspace(
        tmp_path,
        slug="ledger-interop",
        title="台帳互換テスト",
        repos=[{"name": "ai-round-table", "path": None}, "nexus_ai"],
        providers=["claude", "codex"],
    )
    assert created["repos"] == ["ai-round-table", "nexus_ai"]
    seats = json.loads((tmp_path / "minutes" / "ledger-interop" / "seats.json").read_text(encoding="utf-8"))
    assert "rt/ledger-interop/codex" in seats
    assert "rt/ledger-interop/claude" in seats

    adopt_spec(tmp_path, "ledger-interop", text="仕様v1", reason="テスト理由")
    record_learning(tmp_path, "ledger-interop", card_id="lc-1", title="カード", status="understood")
    prepare_worktree_handoff(
        tmp_path,
        "ledger-interop",
        target_repo="ai-round-table",
        worktree_branch="feat/test",
        provider="codex",
        allowed_scope="roundtable/**",
        acceptance_criteria=["pytest"],
    )
    build_relay_packets(
        tmp_path,
        "ledger-interop",
        focus_prompt="差分統合",
        target_providers=["claude", "codex"],
        quoted_opinions=[{"provider": "claude", "summary": "案A"}],
    )
    bind_seat_session(
        tmp_path,
        "ledger-interop",
        provider="codex",
        thread_ref="11111111-2222-3333-4444-555555555555",
        window_hint="ai-round-table",
    )

    tp = ensure_topic(tmp_path, "ledger-interop")
    # 既存 Journal.load が LedgerDirtyError を出さずに読み込めること
    j = Journal.load(tp)
    assert j.data["round"] == 2
    assert any(a["action"] == "workspace.adopt" for a in j.data["human_actions"])


def test_chatgpt_shortcuts_never_fakes_delivered(monkeypatch) -> None:
    adapter = ChatGPTShortcutsAdapter()
    monkeypatch.setattr(
        adapter,
        "health",
        lambda: AdapterHealth("chatgpt", 2, True, "macos-shortcuts", "mocked"),
    )
    receipt = adapter.dispatch(invocation_id="inv-1", topic_slug="t1", instruction="hi", dry_run=False)
    assert receipt.status == "queued_manual"
    assert receipt.status != "delivered"
