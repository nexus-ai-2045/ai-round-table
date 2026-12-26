from __future__ import annotations

from pathlib import Path

from roundtable import ai_profiles, consensus, roundtable_os


def test_ai_profiles_registry_and_recommendations() -> None:
    profiles = ai_profiles.list_profiles()
    names = {p["provider"] for p in profiles}
    assert {"codex", "claude", "gemini", "antigravity", "grok"}.issubset(names)
    assert ai_profiles.get_profile("codex").short_badge == "堅牢実装"
    assert ai_profiles.get_profile("claude").short_badge == "創造設計"
    assert ai_profiles.get_profile("grok").short_badge == "高速調査"

    rec = ai_profiles.recommend_assignments(["grok", "claude", "codex"], "research")
    assert rec[0]["provider"] == "grok"
    impl_rec = ai_profiles.recommend_assignments(["grok", "claude", "codex"], "implement")
    assert impl_rec[0]["provider"] == "codex"


def test_extract_structured_signals_mentions_and_ideas() -> None:
    text = (
        "設計方針には同意します。\n"
        "[BLOCKING] @codex: FileLock の再入境界を確認できますか？\n"
        "質問[grok]: 最新類似OSSのライセンス差分を調査してほしい\n"
        "改善案: 合議後に自動で3案ベンチマーク表を出力する\n"
    )
    sig = consensus.extract_structured_signals(text, from_actor="claude", provider="claude")
    assert sig["stance"] == "agree"
    assert len(sig["questions"]) == 2
    assert sig["questions"][0]["toActorId"] == "codex"
    assert sig["questions"][0]["blocking"] is True
    assert sig["questions"][1]["toActorId"] == "grok"
    assert sig["questions"][1]["blocking"] is False
    assert len(sig["ideas"]) == 1
    assert "3案ベンチマーク" in sig["ideas"][0]["detail"]


def test_consensus_evaluation_gates_and_routing() -> None:
    agree_ops = [
        {"seatId": "claude-1", "provider": "claude", "summary": "同意します。問題なし。"},
        {"seatId": "codex-1", "provider": "codex", "summary": "LGTM 承認します。"},
    ]
    blocked = consensus.evaluate_round_consensus(agree_ops, open_blocking_questions=1)
    assert blocked["stage"] == "awaiting_answers"
    assert blocked["autoProceed"] is False

    unanimous = consensus.evaluate_round_consensus(agree_ops, open_blocking_questions=0)
    assert unanimous["stage"] == "unanimous_auto_ready"
    assert unanimous["autoProceed"] is True
    assert unanimous["unanimous"] is True
    assert unanimous["weightedTally"]["agree"] == 2.3

    mixed_ops = [
        {"seatId": "claude-1", "provider": "claude", "summary": "賛成します"},
        {"seatId": "grok-1", "provider": "grok", "summary": "別案があります: SQLiteのみにする"},
    ]
    design = consensus.evaluate_round_consensus(mixed_ops)
    assert design["stage"] == "prototype_arena"
    assert design["autoProceed"] is False

    emp = consensus.evaluate_round_consensus(mixed_ops, conflict_kind_hint="empirical")
    assert emp["stage"] == "empirical_tiebreak"

    chair = consensus.evaluate_round_consensus(mixed_ops, conflict_kind_hint="irreversible")
    assert chair["stage"] == "chair_escalation"
    assert chair["requiresChair"] is True


def test_rank_prototype_benchmarks_deterministic() -> None:
    protos = [
        {"id": "a", "label": "案A", "owner": "claude", "passed": True, "score": 88, "latencyMs": 12.0},
        {"id": "b", "label": "案B", "owner": "codex", "passed": True, "score": 88, "latencyMs": 8.0},
        {"id": "c", "label": "案C", "owner": "grok", "passed": False, "score": 99, "latencyMs": 1.0},
    ]
    res = consensus.rank_prototype_benchmarks(protos)
    assert res["winner"]["id"] == "b"
    assert "passed=True" in res["rationale"]


def test_build_relay_packets_injects_targeted_questions(tmp_path: Path) -> None:
    root = tmp_path.resolve() / "rt-relay"
    roundtable_os.create_topic_workspace(root, slug="q-relay", title="質問注入", repos=["r1"], providers=["claude", "codex"])
    relayed = roundtable_os.build_relay_packets(
        root,
        "q-relay",
        focus_prompt="設計の詰まりを確認",
        target_providers=["claude", "codex"],
        open_questions=[
            {
                "status": "open",
                "blocking": True,
                "fromActorId": "claude",
                "toActorId": "codex",
                "questionText": "ロック境界は安全か？",
            }
        ],
    )
    by_prov = {p["provider"]: p for p in relayed["packets"]}
    assert by_prov["codex"]["questionCount"] == 1
    assert "[BLOCKING]" in by_prov["codex"]["instruction"]
    assert "ロック境界は安全か？" in by_prov["codex"]["instruction"]
    assert by_prov["claude"]["questionCount"] == 0


def test_consensus_dedups_seat_and_detects_japanese_negation() -> None:
    dup_ops = [
        {"seatId": "claude-1", "provider": "claude", "summary": "同意します"},
        {"seatId": "claude-1", "provider": "claude", "summary": "LGTM 承認"},
    ]
    res = consensus.evaluate_round_consensus(dup_ops)
    assert res["stage"] == "collecting"
    assert res["autoProceed"] is False

    assert consensus.infer_stance("この方針には同意しません") == "reject"
    assert consensus.infer_stance("この案には賛成しない") == "reject"
