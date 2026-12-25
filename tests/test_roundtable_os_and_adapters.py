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
from roundtable.seat_adapters import (
    AdapterHealth,
    AdapterRegistry,
    CodexSeatAdapter,
    DeliveryUnknownError,
    PreflightUnavailableError,
    UsageHint,
    parse_agy_usage_tsv,
)


class _FailingPreflightAdapter:
    provider = "broken"
    tier = 1
    capabilities = frozenset({"send"})

    def health(self) -> AdapterHealth:
        return AdapterHealth(self.provider, 1, False, "broken-ipc", "未起動")

    def usage_status(self) -> UsageHint:
        return UsageHint(self.provider, None, "未取得", "--", "test")

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True):
        raise PreflightUnavailableError("process not running")


class _AmbiguousAdapter(_FailingPreflightAdapter):
    provider = "ambiguous"

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True):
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
    usage = adapter.usage_status()
    assert usage.used_percent == 38
    assert usage.source == "codex-sqlite"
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
