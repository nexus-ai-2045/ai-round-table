from __future__ import annotations

from pathlib import Path

import pytest

from roundtable import memory_db, roundtable_os


def test_human_ai_separation_and_source_uri_required(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    with pytest.raises(ValueError, match="actor_type"):
        memory_db.upsert_memory_event(
            root, topic_slug="t1", event_kind="opinion", actor_type="bot",
            actor_id="x", title="t", content="c", source_uri="uri://1",
        )
    with pytest.raises(ValueError, match="source_uri"):
        memory_db.upsert_memory_event(
            root, topic_slug="t1", event_kind="opinion", actor_type="ai",
            actor_id="claude", title="t", content="c", source_uri="   ",
        )
    memory_db.upsert_memory_event(
        root, topic_slug="t1", event_kind="prompt", actor_type="human",
        actor_id="chair", title="座長プロンプト", content="記憶DBの比較検討", source_uri="topic://t1/p1",
    )
    memory_db.upsert_memory_event(
        root, topic_slug="t1", event_kind="opinion", actor_type="ai",
        actor_id="codex", provider="codex", title="Codex意見", content="SQLiteとFTS5で十分です", source_uri="session://codex/1",
    )
    bundle = memory_db.get_topic_memory_bundle(root, "t1")
    assert bundle["actorCounts"] == {"human": 1, "ai": 1, "system": 0}


def test_japanese_cjk_search_and_bitemporal_supersede(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    old = memory_db.upsert_memory_event(
        root, topic_slug="t-mem", event_kind="spec", actor_type="human",
        actor_id="chair", title="旧設計方針", content="外部ベクトルDBを検討中", source_uri="topic://t-mem/v1",
    )
    new = memory_db.supersede_event(
        root, old["eventId"],
        topic_slug="t-mem", event_kind="spec", actor_type="human",
        actor_id="chair", title="新設計方針", content="SQLite単一ファイルと日本語部分一致検索を採用",
        source_uri="topic://t-mem/v2",
    )
    active_hits = memory_db.search_memory(root, "ベクトル", topic_slug="t-mem")["items"]
    assert active_hits == []

    all_hits = memory_db.search_memory(root, "ベクトル", topic_slug="t-mem", include_superseded=True)["items"]
    assert len(all_hits) == 1
    assert all_hits[0]["eventId"] == old["eventId"]
    assert all_hits[0]["supersededBy"] == new["eventId"]
    assert all_hits[0]["validTo"] is not None

    cjk_hits = memory_db.search_memory(root, "日本語部分一致")
    assert any(item["eventId"] == new["eventId"] for item in cjk_hits["items"])
    assert any(edge["relation"] == "supersedes" for edge in cjk_hits["relatedEdges"])


def test_decision_provenance_enforced(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    with pytest.raises(ValueError, match="rationale"):
        memory_db.record_decision(
            root, topic_slug="t-dec", decision_kind="unanimous_auto",
            decided_by_type="system", decided_by_id="consensus",
            summary="採用", rationale=" ", evidence_uris=["topic://t-dec/v1"],
        )
    with pytest.raises(ValueError, match="evidence_uri"):
        memory_db.record_decision(
            root, topic_slug="t-dec", decision_kind="unanimous_auto",
            decided_by_type="system", decided_by_id="consensus",
            summary="採用", rationale="全員一致", evidence_uris=[],
        )
    dec = memory_db.record_decision(
        root, topic_slug="t-dec", decision_kind="unanimous_auto",
        decided_by_type="system", decided_by_id="consensus",
        summary="SQLiteを採用", rationale="全員一致かつ運用ゼロ",
        adopted_from_actors=["claude", "codex"],
        evidence_uris=["topic://t-dec/specs/spec_v1.md"],
    )
    assert dec["rationale"] == "全員一致かつ運用ゼロ"
    assert dec["adoptedFromActors"] == ["claude", "codex"]


def test_conflict_max_three_prototypes_and_resolve(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    conf = memory_db.open_conflict(
        root, topic_slug="t-conf", title="検索エンジン選定", conflict_kind="design",
        positions=[{"actor": "claude", "stance": "alternative"}],
    )
    for idx in range(1, 4):
        conf = memory_db.add_prototype_benchmark(
            root, conf["conflictId"], proto_id=f"p{idx}", label=f"案{idx}",
            owner="codex", passed=True, score=70 + idx * 10, latency_ms=20.0 - idx,
        )
    assert len(conf["prototypes"]) == 3
    with pytest.raises(ValueError, match="max 3"):
        memory_db.add_prototype_benchmark(
            root, conf["conflictId"], proto_id="p4", label="案4",
            owner="grok", passed=True, score=99,
        )
    # 同一 proto_id は置換可能
    conf = memory_db.add_prototype_benchmark(
        root, conf["conflictId"], proto_id="p2", label="案2改良",
        owner="claude", passed=True, score=98, latency_ms=8.0,
    )
    assert len(conf["prototypes"]) == 3
    resolved = memory_db.resolve_conflict(
        root, conf["conflictId"], strategy="prototype_win", winner_id="p2",
        rationale="案2改良が最高スコアかつ最速", decided_by_type="system", decided_by_id="consensus",
    )
    assert resolved["conflict"]["status"] == "resolved"
    assert resolved["decision"]["decisionKind"] == "prototype_win"


def test_targeted_questions_ideas_and_consolidation(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    q = memory_db.ask_targeted_question(
        root, topic_slug="t-qa", from_actor_type="ai", from_actor_id="claude",
        to_actor_id="codex", question_text="排他ロックの粒度は妥当か？", blocking=True,
    )
    assert len(memory_db.list_targeted_questions(root, topic_slug="t-qa", status="open")) == 1
    answered = memory_db.answer_targeted_question(
        root, q["questionId"], answer_text="topic単位ロックで十分",
        answered_by_type="ai", answered_by_id="codex",
    )
    assert answered["status"] == "answered"

    idea = memory_db.record_improvement_idea(
        root, source_topic_slug="t-qa", actor_type="ai", actor_id="grok", provider="grok",
        title="睡眠時統合スコア改善", detail="Salience に鮮度と異分野結合係数を加える", impact_score=5,
    )
    promoted = memory_db.promote_idea(root, idea["ideaId"], "t-sleep-v2")
    assert promoted["status"] == "promoted"
    assert promoted["promotedTopicSlug"] == "t-sleep-v2"

    # 別トピック間で共通語を持つイベントを追加して Sleep-Time 統合を確認
    memory_db.upsert_memory_event(
        root, topic_slug="t-qa", event_kind="learning", actor_type="human",
        actor_id="chair", title="形式検証不変条件", content="roundtable memory_db SQLite provenance 監査",
        source_uri="topic://t-qa/learn",
    )
    memory_db.upsert_memory_event(
        root, topic_slug="t-sleep-v2", event_kind="learning", actor_type="human",
        actor_id="chair", title="記憶グラフ整合", content="roundtable memory_db SQLite provenance 統合",
        source_uri="topic://t-sleep-v2/learn",
    )
    cons = memory_db.consolidate_memory(root)
    assert cons["edgesAdded"] >= 1
    assert cons["activeEvents"] >= 4


def test_sync_topic_to_memory_is_idempotent(tmp_path: Path) -> None:
    root = tmp_path.resolve() / "rt"
    roundtable_os.create_topic_workspace(root, slug="sync-t", title="同期テスト", repos=["r1"], providers=["claude"])
    roundtable_os.adopt_spec(root, "sync-t", text="初期仕様", reason="合意")
    roundtable_os.record_learning(root, "sync-t", card_id="c1", title="排他制御", status="understood", memo="FileLock利用")

    s1 = memory_db.sync_topic_to_memory(root, "sync-t")
    s2 = memory_db.sync_topic_to_memory(root, "sync-t")
    assert s1["events"] >= 2
    assert s1["events"] == s2["events"]
    bundle = memory_db.get_topic_memory_bundle(root, "sync-t")
    event_ids = [e["eventId"] for e in bundle["events"]]
    assert len(event_ids) == len(set(event_ids))


def test_like_escape_supersede_guard_and_conflict_guards(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    e1 = memory_db.upsert_memory_event(
        root, topic_slug="esc", event_kind="opinion", actor_type="ai",
        actor_id="claude", title="memory_dbチェック", content="通常の本文", source_uri="session://1",
    )
    memory_db.upsert_memory_event(
        root, topic_slug="esc", event_kind="opinion", actor_type="ai",
        actor_id="codex", title="memoryXdbチェック", content="誤一致対象", source_uri="session://2",
    )
    # % と _ がワイルドカード展開されないこと
    assert memory_db.search_memory(root, "%", topic_slug="esc")["items"] == []
    hits_underscore = memory_db.search_memory(root, "memory_db", topic_slug="esc")["items"]
    assert [h["eventId"] for h in hits_underscore] == [e1["eventId"]]

    # 自己置換・二重置換の拒否
    with pytest.raises(ValueError, match="differ"):
        memory_db.supersede_event(
            root, e1["eventId"], new_event_id=e1["eventId"],
            topic_slug="esc", event_kind="opinion", actor_type="ai",
            actor_id="claude", title="self", content="self", source_uri="session://1b",
        )
    memory_db.supersede_event(
        root, e1["eventId"],
        topic_slug="esc", event_kind="opinion", actor_type="ai",
        actor_id="claude", title="v2", content="v2", source_uri="session://1c",
    )
    with pytest.raises(ValueError, match="already superseded"):
        memory_db.supersede_event(
            root, e1["eventId"],
            topic_slug="esc", event_kind="opinion", actor_type="ai",
            actor_id="claude", title="v3", content="v3", source_uri="session://1d",
        )

    # 解決済み conflict と不正 strategy の拒否
    conf = memory_db.open_conflict(root, topic_slug="esc", title="競合", conflict_kind="design", positions=[])
    with pytest.raises(ValueError, match="invalid resolution strategy"):
        memory_db.resolve_conflict(
            root, conf["conflictId"], strategy="bogus", winner_id="a",
            rationale="r", decided_by_type="human", decided_by_id="chair",
        )
    memory_db.resolve_conflict(
        root, conf["conflictId"], strategy="prototype_win", winner_id="a",
        rationale="実測勝案", decided_by_type="system", decided_by_id="consensus",
    )
    with pytest.raises(ValueError, match="already resolved"):
        memory_db.add_prototype_benchmark(
            root, conf["conflictId"], proto_id="p9", label="late", owner="codex", passed=True, score=90,
        )
    with pytest.raises(ValueError, match="already resolved"):
        memory_db.resolve_conflict(
            root, conf["conflictId"], strategy="chair_override", winner_id="b",
            rationale="再解決", decided_by_type="human", decided_by_id="chair",
        )
