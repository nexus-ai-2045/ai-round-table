from __future__ import annotations

import json
from pathlib import Path

from roundtable.deck_bridge import build_deck_state
from roundtable.journal import Journal
from roundtable.paths import ensure_topic
from roundtable.roundtable_os import bind_seat_session, create_topic_workspace
from roundtable.session_collector import (
    collect_topic_responses,
    discover_local_sessions,
    extract_latest_assistant_response,
)

_CLAUDE_ID = "aaaaaaaa-1111-2222-3333-444444444444"
_CODEX_ID = "bbbbbbbb-1111-2222-3333-555555555555"
_AGY_ID = "cccccccc-1111-2222-3333-666666666666"


def _seed_local_sessions(tmp_path: Path) -> tuple[Path, Path, Path]:
    claude_dir = tmp_path / "claude" / "projects" / "my-repo"
    claude_dir.mkdir(parents=True)
    (claude_dir / f"{_CLAUDE_ID}.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "user", "cwd": "/work/ai-round-table", "message": {"content": "設計レビューして"}}),
            json.dumps({
                "type": "assistant",
                "timestamp": "2026-12-26T01:00:00Z",
                "message": {"content": [{"type": "text", "text": "結論:\n- CSRF対策としてローカルBearerトークン必須\n- ledger.commitで整合性を守る"}]},
            }),
        ]) + "\n",
        encoding="utf-8",
    )

    codex_dir = tmp_path / "codex" / "sessions" / "2026" / "12" / "26"
    codex_dir.mkdir(parents=True)
    (codex_dir / f"rollout-2026-12-26T01-00-00-{_CODEX_ID}.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": _CODEX_ID, "cwd": "/work/ai-round-table"}}),
            json.dumps({"type": "response_item", "payload": {"role": "user", "content": [{"type": "input_text", "text": "UI整理案"}]}}),
            json.dumps({
                "type": "response_item",
                "timestamp": "2026-12-26T01:05:00Z",
                "payload": {"role": "assistant", "content": [{"type": "output_text", "text": "- 上部タブを廃止して席リストへ一本化\n- 未取得残量は--で表示"}]},
            }),
        ]) + "\n",
        encoding="utf-8",
    )

    agy_dir = tmp_path / "agy" / "brain" / _AGY_ID / ".system_generated" / "logs"
    agy_dir.mkdir(parents=True)
    (agy_dir / "transcript.jsonl").write_text(
        "\n".join([
            json.dumps({"role": "user", "content": "全体統合を確認"}),
            json.dumps({
                "role": "model",
                "timestamp": "2026-12-26T01:10:00Z",
                "content": "- 複数リポのAEL検査を並列実行する",
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    return tmp_path / "claude" / "projects", tmp_path / "codex" / "sessions", tmp_path / "agy" / "brain"


def test_discover_and_extract_across_three_providers(tmp_path: Path) -> None:
    c_dir, x_dir, a_dir = _seed_local_sessions(tmp_path)
    found = discover_local_sessions(
        claude_projects_dir=c_dir,
        codex_sessions_dir=x_dir,
        antigravity_brain_dir=a_dir,
        repo_filter="ai-round-table",
    )
    by_prov = {item["provider"]: item for item in found}
    assert set(by_prov) == {"claude", "codex", "antigravity"}
    assert by_prov["claude"]["threadRef"] == _CLAUDE_ID
    assert "CSRF対策" in by_prov["claude"]["latestSnippet"]
    assert by_prov["codex"]["threadRef"] == _CODEX_ID
    assert by_prov["antigravity"]["threadRef"] == _AGY_ID

    extracted = extract_latest_assistant_response(
        "claude", _CLAUDE_ID, claude_projects_dir=c_dir
    )
    assert extracted is not None
    assert "CSRF対策としてローカルBearerトークン必須" in extracted["keyPoints"][0]
    assert len(extracted["responseSha256"]) == 64


def test_bind_collect_and_state_projection_show_real_summaries(tmp_path: Path) -> None:
    c_dir, x_dir, a_dir = _seed_local_sessions(tmp_path)
    root = tmp_path / "minutes-root"
    create_topic_workspace(
        root,
        slug="collect-topic",
        title="回答収集テスト",
        repos=["ai-round-table"],
        providers=["claude", "codex"],
    )
    bind_seat_session(root, "collect-topic", provider="claude", thread_ref=_CLAUDE_ID, window_hint="ai-round-table")
    bind_seat_session(root, "collect-topic", provider="codex", thread_ref=_CODEX_ID, window_hint="ai-round-table")

    # Journal.load が LedgerDirtyError にならないこと
    Journal.load(ensure_topic(root, "collect-topic"))

    collected = collect_topic_responses(
        root,
        "collect-topic",
        claude_projects_dir=c_dir,
        codex_sessions_dir=x_dir,
        antigravity_brain_dir=a_dir,
    )
    assert len(collected["collected"]) == 2
    assert len(collected["differences"]) == 2

    state = build_deck_state(root)
    sess = state["sessions"][0]
    assert sess["adoptGateReady"] is True
    assert sess["collectedCount"] == 2
    assert len(sess["comparisonNotes"]) == 2
    by_prov = {t["provider"]: t for t in sess["threads"]}
    assert "CSRF対策" in by_prov["claude"]["summary"]
    assert by_prov["claude"]["hasCollectedAnswer"] is True
    assert "上部タブを廃止" in by_prov["codex"]["summary"]


def test_claude_jsonl_without_cwd_does_not_leak_parent_dir(tmp_path: Path) -> None:
    proj_dir = tmp_path / "claude" / "projects" / "-Users-example-secret-repo"
    proj_dir.mkdir(parents=True)
    sid = "dddddddd-1111-2222-3333-777777777777"
    (proj_dir / f"{sid}.jsonl").write_text(
        json.dumps({"type": "user", "message": {"content": "hello"}}) + "\n",
        encoding="utf-8",
    )
    found = discover_local_sessions(
        claude_projects_dir=tmp_path / "claude" / "projects",
        codex_sessions_dir=tmp_path / "missing-codex",
        antigravity_brain_dir=tmp_path / "missing-agy",
    )
    assert len(found) == 1
    assert found[0]["repoName"] == ""


def test_wave7_antigravity_real_schema_and_markdown_tldr(tmp_path: Path) -> None:
    sid = "eeeeeeee-1111-2222-3333-888888888888"
    agy_dir = tmp_path / "agy" / "brain" / sid / ".system_generated" / "logs"
    agy_dir.mkdir(parents=True)
    (agy_dir / "transcript.jsonl").write_text(
        "\n".join([
            json.dumps({
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": "2026-12-26T10:00:00Z",
                "content": "<USER_REQUEST>\n合議UIの統合方針を教えて\n</USER_REQUEST>\n<ADDITIONAL_METADATA>noise</ADDITIONAL_METADATA>",
            }),
            json.dumps({
                "source": "MODEL",
                "type": "GENERIC",
                "created_at": "2026-12-26T10:00:02Z",
                "content": "TOOL OUTPUT SHOULD BE IGNORED",
            }),
            json.dumps({
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-26T10:00:05Z",
                "content": "**できます。** [ai-round-table](file:///example/README.md) の設計をそのまま活かせます。\n- 1行要点表示\n- 実装結果の返却導線",
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    extracted = extract_latest_assistant_response(
        "antigravity", sid, antigravity_brain_dir=tmp_path / "agy" / "brain"
    )
    assert extracted is not None
    assert "合議UIの統合方針を教えて" in extracted["title"]
    assert "USER_REQUEST" not in extracted["title"]
    assert "TOOL OUTPUT" not in extracted["summary"]
    assert "file:///" not in extracted["summary"]
    assert "ai-round-table" in extracted["summary"]
    assert extracted["tldr"].startswith("できます。")
    assert extracted["updatedAt"] == "2026-12-26T10:00:05Z"


def test_wave7_codex_skips_environment_context_and_agents_wrapper(tmp_path: Path) -> None:
    sid = "ffffffff-1111-2222-3333-999999999999"
    codex_dir = tmp_path / "codex" / "sessions" / "2026" / "12" / "26"
    codex_dir.mkdir(parents=True)
    (codex_dir / f"rollout-2026-12-26T10-00-00-{sid}.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": sid, "cwd": "/work/ai-round-table"}}),
            json.dumps({"type": "response_item", "payload": {"role": "user", "content": [{"type": "input_text", "text": "<environment_context><cwd>/work</cwd></environment_context>"}]}}),
            json.dumps({"type": "response_item", "payload": {"role": "user", "content": [{"type": "input_text", "text": "# AGENTS.md instructions for /work\n<INSTRUCTIONS>rules</INSTRUCTIONS>"}]}}),
            json.dumps({"type": "response_item", "payload": {"role": "user", "content": [{"type": "input_text", "text": "本当に表示したい議題タイトル"}]}}),
            json.dumps({"type": "response_item", "payload": {"role": "assistant", "content": [{"type": "output_text", "text": "完了しました。\n- 差分整理済み"}]}}),
        ]) + "\n",
        encoding="utf-8",
    )
    found = discover_local_sessions(
        claude_projects_dir=tmp_path / "missing-c",
        codex_sessions_dir=tmp_path / "codex" / "sessions",
        antigravity_brain_dir=tmp_path / "missing-a",
    )
    assert len(found) == 1
    assert found[0]["title"] == "本当に表示したい議題タイトル"
    assert "environment_context" not in found[0]["title"]
