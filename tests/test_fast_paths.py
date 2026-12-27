"""速くした経路が、改ざん検知と最新表示を弱めていないことを確かめる。"""
import json
import os
import subprocess

import pytest

from roundtable import deck_bridge, ledger
from roundtable.deck_bridge import build_deck_state
from roundtable.journal import Journal
from roundtable.paths import ensure_topic
from roundtable.roundtable_os import create_topic_workspace


def _count_git(monkeypatch):
    calls = []
    real = ledger._git
    monkeypatch.setattr(ledger, "_git", lambda cwd, *a: calls.append(a) or real(cwd, *a))
    return calls


def test_state_change_runs_only_check_and_commit(tmp_path, monkeypatch):
    journal = Journal.load(ensure_topic(tmp_path, "t1"))
    inv = journal.new_invocation("codex", 1)
    calls = _count_git(monkeypatch)
    journal.set_state(inv, "delivered")
    assert ["status" in calls[0], "commit" in calls[1], len(calls)] == [True, True, 2]


def test_state_change_still_stops_on_outside_edit(tmp_path):
    tp = ensure_topic(tmp_path, "t1")
    journal = Journal.load(tp)
    inv = journal.new_invocation("codex", 1)
    tp.journal.write_text(tp.journal.read_text() + "\n")
    with pytest.raises(ledger.LedgerDirtyError):
        journal.set_state(inv, "delivered")


def test_rejected_transition_writes_nothing(tmp_path):
    tp = ensure_topic(tmp_path, "t1")
    journal = Journal.load(tp)
    inv = journal.new_invocation("codex", 1)
    Journal.load(tp).set_state(inv, "failed")
    before = tp.journal.read_bytes()
    with pytest.raises(ValueError, match="invalid transition"):
        journal.set_state(inv, "merged")
    assert tp.journal.read_bytes() == before


@pytest.mark.parametrize("shape", ["plain", "subdir", "linked", "fake-git-dir", "core-worktree", "none"])
def test_root_matches_git_answer(tmp_path, shape):
    repo = tmp_path / "repo"
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    target = repo
    if shape != "none":
        git("init", "-q")
    if shape in ("subdir", "fake-git-dir"):
        target = repo / "a"
        target.mkdir()
    if shape == "fake-git-dir":
        (target / ".git").mkdir()
    if shape == "linked":
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x")
        target = tmp_path / "linked"
        git("worktree", "add", "-q", str(target))
    if shape == "core-worktree":
        (tmp_path / "other").mkdir()
        git("config", "core.worktree", str(tmp_path / "other"))
    answer = ledger._git(target, "rev-parse", "--show-toplevel")
    expected = os.path.realpath(answer.stdout.strip()) if answer.returncode == 0 else None
    actual = ledger.work_tree_root(target)
    assert (str(actual) if actual else None) == expected


def test_deck_state_follows_file_changes(tmp_path):
    create_topic_workspace(tmp_path, slug="t1", title="x", repos=["r"], providers=["codex"])
    label = lambda: build_deck_state(tmp_path)["sessions"][0]["threads"][0]["status"]
    assert label() == label() == "idle"
    path = tmp_path / "minutes" / "t1" / "journal.json"
    data = json.loads(path.read_text())
    data["invocations"]["i1"] = {"participant": "codex", "round": 1, "state": "delivered"}
    path.write_text(json.dumps(data))
    assert label() == "running"
    (path.parent / "deliveries").mkdir(exist_ok=True)
    path.with_name("moved.json").write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to("moved.json")
    assert build_deck_state(tmp_path)["sessions"] == []


def test_plain_root_needs_no_git(tmp_path, monkeypatch):
    ensure_topic(tmp_path, "t1")
    calls = _count_git(monkeypatch)
    assert ledger.work_tree_root(tmp_path / "minutes" / "t1") == tmp_path.resolve()
    assert calls == []


@pytest.mark.parametrize("ignored", [False, True])
@pytest.mark.parametrize("damage", ["empty-head", "bad-head", "objects-mode"])
def test_broken_root_never_reaches_outer_repo(tmp_path, damage, ignored):
    if damage == "objects-mode" and (os.name == "nt" or os.geteuid() == 0):
        pytest.skip("権限で壊せない環境")
    outer = tmp_path / "outer"
    root = outer / "root"
    root.mkdir(parents=True)
    git = lambda cwd, *a: subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
        check=True, capture_output=True, text=True).stdout
    git(outer, "init", "-q")
    if ignored:
        (outer / ".gitignore").write_text("root/\n")
        git(outer, "add", ".gitignore")
    git(outer, "commit", "-q", "--allow-empty", "-m", "outer")
    git(root, "init", "-q")
    tp = ensure_topic(root, "t1")
    journal = Journal.load(tp)
    inv = journal.new_invocation("codex", 1)
    objects = root / ".git" / "objects"
    if damage == "objects-mode":
        objects.chmod(0o600)
    else:
        (root / ".git" / "HEAD").write_text("" if damage == "empty-head" else "xx\n")
    try:
        tp.journal.write_text(tp.journal.read_text().replace('"prepared"', '"merged"'))
        with pytest.raises(ledger.LedgerError):
            Journal.load(tp)
        with pytest.raises(ledger.LedgerError):
            journal.set_state(inv, "delivered")
        if not ignored:
            with pytest.raises(ledger.LedgerError):
                create_topic_workspace(root, slug="t2", title="x", repos=["r"], providers=["codex"])
            assert not (root / "minutes" / "t2" / "journal.json").exists()
    finally:
        objects.chmod(0o755)
    assert git(outer, "log", "--format=%s").splitlines() == ["outer"]
    assert git(outer, "diff", "--cached", "--name-only") == ""


@pytest.mark.skipif(os.name == "nt", reason="symlink の作成に権限が要る")
@pytest.mark.parametrize("level", ["minutes", "root", "parent"])
def test_deck_state_rechecks_when_a_parent_becomes_a_link(tmp_path, level):
    root = tmp_path / "parent" / "root"
    root.mkdir(parents=True)
    create_topic_workspace(root, slug="t1", title="x", repos=["r"], providers=["codex"])
    assert len(build_deck_state(root)["sessions"]) == 1
    target = {"minutes": root / "minutes", "root": root, "parent": root.parent}[level]
    moved = target.with_name("moved")
    target.rename(moved)
    target.symlink_to(moved, target_is_directory=True)
    expected = deck_bridge.export_topic(root, "t1").get("status") == "available"
    assert bool(build_deck_state(root)["sessions"]) == expected
