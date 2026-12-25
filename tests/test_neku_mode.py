from __future__ import annotations

from pathlib import Path

from roundtable.neku_mode import (
    build_role_packets,
    check_ael_spec,
    check_multi_repo_ael,
    discover_nex_mode_skill,
    resolve_mode,
)


def test_resolve_mode_accepts_japanese_and_english() -> None:
    assert resolve_mode("設計").mode_key == "design"
    assert resolve_mode("implement").mode_key == "implement"
    assert resolve_mode("unknown-mode").mode_key == "design"


def test_build_role_packets_assigns_roles_and_pstack_flow() -> None:
    plan = build_role_packets(
        topic_slug="deck-v2",
        prompt="左半分ワークスペースと折り紙タブの設計を詰めて",
        mode_name="設計",
        providers=["antigravity", "claude", "grok"],
        repos=["ai-round-table", "nexus_ai"],
    )
    assert plan["mode_key"] == "design"
    assert "interrogate" in plan["pstack_flow"]
    assert plan["require_decision_gate"] is True
    assert plan["require_ael_check"] is True
    assert len(plan["packets"]) == 3
    by_prov = {p["provider"]: p for p in plan["packets"]}
    assert by_prov["claude"]["role"] == "構造設計"
    assert by_prov["grok"]["role"] == "逆張りレビュー"
    assert "ai-round-table" in by_prov["antigravity"]["instruction"]


def test_check_ael_spec_reports_not_configured_without_ael_dir(tmp_path: Path) -> None:
    res = check_ael_spec(tmp_path)
    assert res["status"] == "not_configured"


def test_resolve_mode_accepts_nex_mode_aliases() -> None:
    assert resolve_mode("feature").mode_key == "design"
    assert resolve_mode("investigation").mode_key == "research"
    assert resolve_mode("bug-fix").mode_key == "implement"
    assert resolve_mode("shipping").mode_key == "review"
    assert resolve_mode("修正").mode_key == "implement"
    assert resolve_mode("マージ").mode_key == "review"
    assert resolve_mode("PR").mode_key == "review"


def test_discover_nex_mode_skill_and_playbook_mapping(tmp_path: Path) -> None:
    missing = discover_nex_mode_skill([tmp_path / "absent"])
    assert missing == {"available": False, "skill_name": "nex-mode", "has_find_steps": False}

    skill_dir = tmp_path / "nex-mode"
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: nex-mode\n---\n", encoding="utf-8")
    (skill_dir / "scripts" / "find_steps.py").write_text("# stub\n", encoding="utf-8")

    found = discover_nex_mode_skill([skill_dir])
    assert found == {"available": True, "skill_name": "nex-mode", "has_find_steps": True}

    plan = build_role_packets(
        topic_slug="nex-test",
        prompt="PR確認",
        mode_name="shipping",
        providers=["claude"],
    )
    assert plan["playbook"] == "shipping"
    assert "nex_mode_skill" in plan
    assert plan["nex_mode_skill"]["skill_name"] == "nex-mode"


def test_check_multi_repo_ael_strict_aggregation(tmp_path: Path) -> None:
    r1 = tmp_path / "repo-a"
    r2 = tmp_path / "repo-b"
    r1.mkdir()
    r2.mkdir()

    def fake_mixed(path: Path, *, repo_name: str | None = None) -> dict:
        if path == r1:
            return {"repo": repo_name, "head_sha": "abc", "dirty": False, "ael_version": "1", "exit_code": 0, "diagnostic_count": 0, "status": "passed", "detail": "ok"}
        return {"repo": repo_name, "head_sha": "def", "dirty": False, "ael_version": None, "exit_code": None, "diagnostic_count": None, "status": "not_configured", "detail": "none"}

    mixed = check_multi_repo_ael([{"name": "a", "path": str(r1)}, {"name": "b", "path": str(r2)}], checker=fake_mixed)
    assert mixed["status"] == "incomplete"

    def fake_fail(path: Path, *, repo_name: str | None = None) -> dict:
        return {"repo": repo_name, "head_sha": "abc", "dirty": False, "ael_version": "1", "exit_code": 1, "diagnostic_count": 2, "status": "failed" if path == r2 else "passed", "detail": "err"}

    failed = check_multi_repo_ael([{"name": "a", "path": str(r1)}, {"name": "b", "path": str(r2)}], checker=fake_fail)
    assert failed["status"] == "failed"

    def fake_dirty(path: Path, *, repo_name: str | None = None) -> dict:
        return {"repo": repo_name, "head_sha": "abc", "dirty": (path == r2), "ael_version": "1", "exit_code": 0, "diagnostic_count": 0, "status": "passed", "detail": "ok"}

    dirty = check_multi_repo_ael([{"name": "a", "path": str(r1)}, {"name": "b", "path": str(r2)}], checker=fake_dirty)
    assert dirty["status"] == "passed_dirty"

    def fake_clean(path: Path, *, repo_name: str | None = None) -> dict:
        return {"repo": repo_name, "head_sha": "abc", "dirty": False, "ael_version": "1", "exit_code": 0, "diagnostic_count": 0, "status": "passed", "detail": "ok"}

    clean = check_multi_repo_ael([{"name": "a", "path": str(r1)}, {"name": "b", "path": str(r2)}], checker=fake_clean)
    assert clean["status"] == "passed"
    assert clean["detail"] == "2/2 passed"

    missing_path = check_multi_repo_ael([{"name": "c", "path": None}], checker=fake_clean)
    assert missing_path["status"] == "incomplete"
