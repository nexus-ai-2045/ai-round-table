from __future__ import annotations

from pathlib import Path

import pytest

from roundtable.mcp_bridge import (
    NexusMemoryGraphBridge,
    SqlewSyncBridge,
    draft_topic_from_kanary_json,
)
from roundtable.roundtable_os import (
    adopt_spec,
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
    DeliveryUnknownError,
    PreflightUnavailableError,
    UsageHint,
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


def test_mcp_bridges_fail_open_and_kanary_draft() -> None:
    nmg = NexusMemoryGraphBridge(endpoint=None)
    lookup = nmg.search_knowledge("Outbox pattern")
    assert lookup.status == "unavailable"
    assert lookup.hits == []

    sqlew = SqlewSyncBridge(endpoint=None)
    sync = sqlew.sync_decision({"id": "adopt-1", "spec_version": "v1"})
    assert sync["sqlew_sync_status"] == "pending"

    draft = draft_topic_from_kanary_json({
        "metadata": {"id": "rec-1", "title": "Roundtable 音声メモ"},
        "transcript": {"segments": [{"track": "mic", "text": "左半分ワイドにしたい"}]},
    })
    assert draft["source"] == "kanary-voice"
    assert "左半分ワイドにしたい" in draft["prompt"]
