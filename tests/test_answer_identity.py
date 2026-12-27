"""回答が今の依頼へのものか、送る宛先と本文が人の確認した物かを確かめる。"""
import json
import urllib.error
import urllib.request
import threading

import pytest

from roundtable import deck_bridge
from roundtable.journal import Journal
from roundtable.paths import ensure_topic
from roundtable.roundtable_os import bind_seat_session, create_topic_workspace
from roundtable.seat_adapters import AdapterHealth, AdapterRegistry, DispatchReceipt, PreflightUnavailableError, UsageHint
from roundtable.session_collector import collect_topic_responses

SID = {"claude": "aaaaaaaa-1111-2222-3333-444444444444", "codex": "bbbbbbbb-1111-2222-3333-555555555555"}


class _Adapter:
    tier = 1
    capabilities = frozenset({"send"})

    def __init__(self, provider, reject=False):
        self.provider, self.reject, self.sent = provider, reject, []

    def health(self):
        return AdapterHealth(self.provider, 1, True, "fake", "ok")

    def usage_status(self):
        return UsageHint(self.provider, None, "未取得", "--", "test")

    def dispatch(self, *, invocation_id, topic_slug, instruction, dry_run=True, thread_ref=None):
        if self.reject:
            raise PreflightUnavailableError("未接続")
        self.sent.append((thread_ref, instruction))
        return DispatchReceipt(invocation_id=invocation_id, provider=self.provider, transport="fake",
                               tier=1, status="delivered", detail="ok")


class _Chat:
    """各社の会話記録と同じ形の JSONL。"""

    def __init__(self, base, provider):
        self.provider = provider
        self.path = (base / "claude" / "p" / f"{SID['claude']}.jsonl" if provider == "claude" else
                     base / "codex" / "2026" / "12" / "27" / f"rollout-x-{SID['codex']}.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()

    def add(self, record):
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def say(self, role, text):
        if self.provider == "claude":
            self.add({"type": role, "message": {"role": role, "content": text}})
        else:
            self.add({"type": "response_item", "payload": {"role": role, "content": [{"type": "input_text", "text": text}]}})


def _topic(tmp_path, *providers):
    root = tmp_path / "root"
    create_topic_workspace(root, slug="t1", title="x", repos=["r"], providers=list(providers))
    for p in providers:
        bind_seat_session(root, "t1", provider=p, thread_ref=SID[p])
    return root


def _send(root, adapter, prompt="設計を見て", **extra):
    payload = {"topicSlug": "t1", "prompt": prompt, "providers": [adapter.provider]}
    shown = deck_bridge.preview_deck_dispatch(root, payload)
    reg = AdapterRegistry(adapters={adapter.provider: adapter})
    return deck_bridge.enqueue_deck_dispatch(
        root, {**payload, "dryRun": False, "reviewedDigest": shown["reviewedDigest"], **extra}, registry=reg)


def _collect(root, tmp_path):
    return collect_topic_responses(root, "t1", claude_projects_dir=tmp_path / "claude",
                                   codex_sessions_dir=tmp_path / "codex", antigravity_brain_dir=tmp_path / "none")


def _session(root):
    return deck_bridge.build_deck_state(root)["sessions"][0]


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_only_the_answer_after_the_request_counts(tmp_path, provider):
    root, adapter, chat = _topic(tmp_path, provider), _Adapter(provider), _Chat(tmp_path, provider)
    chat.say("user", "別件の質問")
    chat.say("assistant", "別件への古い回答です")
    assert _send(root, adapter)["ok"]

    waiting = _collect(root, tmp_path)
    assert waiting["collected"] == [] and [p["provider"] for p in waiting["pending"]] == [provider]
    assert _session(root)["adoptGateReady"] is False

    chat.say("user", adapter.sent[0][1])
    chat.say("assistant", "依頼への回答です")
    chat.say("user", "ところで別の話")
    chat.say("assistant", "別の話への回答です")
    got = _collect(root, tmp_path)["collected"]
    assert [g["rawExcerpt"] for g in got] == ["依頼への回答です"]
    assert got[0]["requestId"] in adapter.sent[0][1]
    assert _session(root)["adoptGateReady"] is True


def test_collected_answer_stops_counting_after_a_new_request(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.say("user", adapter.sent[0][1])
    chat.say("assistant", "1回目の回答です")
    _collect(root, tmp_path)
    assert _session(root)["collectedCount"] == 1
    _send(root, adapter, "2回目の依頼")
    session = _session(root)
    assert (session["collectedCount"], session["adoptGateReady"], session["comparisonNotes"]) == (0, False, [])


def test_request_queued_while_claude_is_busy_is_found(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.add({"type": "attachment", "attachment": {"type": "queued_command", "prompt": adapter.sent[0][1]}})
    chat.add({"type": "user", "isMeta": True, "message": {"content": "Stop hook feedback:\n直して"}})
    chat.add({"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}})
    chat.say("assistant", "依頼への回答です")
    assert _collect(root, tmp_path)["collected"][0]["summary"] == "依頼への回答です"


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_words_said_while_still_working_are_not_the_answer(tmp_path, provider):
    root, adapter, chat = _topic(tmp_path, provider), _Adapter(provider), _Chat(tmp_path, provider)
    _send(root, adapter)

    def working(text):
        if provider == "claude":
            chat.add({"type": "assistant", "message": {"stop_reason": "tool_use", "content": [{"type": "text", "text": text}]}})
        else:
            chat.add({"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "commentary",
                                                           "content": [{"type": "output_text", "text": text}]}})

    if provider == "claude":
        chat.add({"type": "attachment", "attachment": {"type": "queued_command", "prompt": adapter.sent[0][1]}})
    else:
        chat.say("user", adapter.sent[0][1])
    working("前の作業を続けています")
    assert _collect(root, tmp_path)["collected"] == []
    chat.say("assistant", "前の作業が終わりました")
    if provider == "claude":
        chat.add({"type": "assistant", "message": {"stop_reason": "tool_use", "content": [{"type": "tool_use"}]}})
        assert _collect(root, tmp_path)["collected"] == []
    working("依頼の作業を始めます")
    assert _collect(root, tmp_path)["collected"] == []
    chat.say("assistant", "依頼への回答です")
    assert _collect(root, tmp_path)["collected"][0]["rawExcerpt"] == "依頼への回答です"


def test_newer_request_made_outside_deck_ends_the_old_link(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.say("user", adapter.sent[0][1])
    chat.say("assistant", "Deck の依頼への回答です")
    _collect(root, tmp_path)
    assert _session(root)["collectedCount"] == 1
    Journal.load(ensure_topic(root, "t1")).new_invocation("claude", 1)
    assert _session(root)["collectedCount"] == 0
    chat.say("user", "コマンドから送った新しい依頼")
    chat.say("assistant", "新しい依頼への回答です")
    got = _collect(root, tmp_path)["collected"][0]
    assert (got["rawExcerpt"], got["requestId"]) == ("新しい依頼への回答です", None)


def _peer(text):
    """待機中の Claude 席へ送った依頼が、会話記録に残る形。"""
    wrapped = '<cross-session-message from-name="AI Round Table">\n' + text.replace("<", "&lt;") + "\n</cross-session-message>"
    return {"type": "user", "isMeta": True, "origin": {"kind": "peer"},
            "message": {"role": "user", "content": "Another Claude session sent a message:\n" + wrapped + "\n\n案内文"}}


def test_request_delivered_to_an_idle_claude_seat_is_found(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.add(_peer(adapter.sent[0][1]))
    chat.say("assistant", "依頼への回答です")
    chat.add(_peer("別のセッションからの連絡"))
    chat.say("assistant", "連絡への返事です")
    assert [c["rawExcerpt"] for c in _collect(root, tmp_path)["collected"]] == ["依頼への回答です"]


CLAUDE_MACHINE = [
    {"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": "<task-notification>x</task-notification>"}},
    {"type": "attachment", "attachment": {"type": "queued_command", "origin": {"kind": "task-notification"}, "prompt": "<task-notification>x"}},
    {"type": "user", "message": {"content": "<ci-monitor-event>x</ci-monitor-event>"}},
    {"type": "user", "message": {"content": "<local-command-stdout>x</local-command-stdout>"}},
    {"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued"}},
    {"type": "user", "isMeta": True, "origin": {"kind": "peer"},
     "message": {"content": 'Another Claude session sent a message:\n<agent-message from="a1">子の報告</agent-message>'}},
    {"type": "attachment", "attachment": {"type": "queued_command", "origin": {"kind": "peer"}, "prompt": '<agent-message from="a1">子の報告'}},
]
CODEX_MACHINE = [
    {"type": "response_item", "payload": {"role": "user", "content": [{"type": "input_text", "text": t}]}}
    for t in ("<subagent_notification>x", "<send_user_message_question_reply>はい", "<skill>x")
]


@pytest.mark.parametrize("provider,record", [("claude", r) for r in CLAUDE_MACHINE] + [("codex", r) for r in CODEX_MACHINE])
def test_machine_notices_do_not_end_the_request(tmp_path, provider, record):
    root, adapter, chat = _topic(tmp_path, provider), _Adapter(provider), _Chat(tmp_path, provider)
    _send(root, adapter)
    chat.say("user", adapter.sent[0][1])
    chat.add(record)
    chat.say("assistant", "調査を裏で始めました")
    chat.add(record)
    chat.say("assistant", "最終回答です")
    assert _collect(root, tmp_path)["collected"][0]["rawExcerpt"] == "最終回答です"


@pytest.mark.parametrize("record", [
    {"type": "assistant", "isApiErrorMessage": True, "message": {"stop_reason": "stop_sequence", "content": "API Error: 500"}},
    {"type": "assistant", "message": {"stop_reason": None, "content": "書きかけの"}},
])
def test_error_or_unfinished_text_is_not_an_answer(tmp_path, record):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.add(_peer(adapter.sent[0][1]))
    chat.add(record)
    assert _collect(root, tmp_path)["collected"] == []
    chat.say("assistant", "依頼への回答です")
    assert len(_collect(root, tmp_path)["collected"]) == 1


def test_answer_written_before_its_completion_record_is_collected(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.add(_peer(adapter.sent[0][1]))

    def part(api_id, stop, text):
        chat.add({"type": "assistant", "message": {"id": api_id, "stop_reason": stop, "content": text}})
        return [c["rawExcerpt"] for c in _collect(root, tmp_path)["collected"]]

    assert part("m1", None, "書きかけの") == []
    assert part("m2", "end_turn", "") == []  # 別の発言の完了では確定しない
    assert part("m3", None, "依頼への回答です") == []
    assert part("m3", "end_turn", "") == ["依頼への回答です"]


def test_error_after_the_answer_keeps_the_answer(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.add(_peer(adapter.sent[0][1]))
    chat.say("assistant", "依頼への回答です")
    chat.add({"type": "assistant", "isApiErrorMessage": True, "message": {"stop_reason": "stop_sequence", "content": "API Error: 500"}})
    assert _collect(root, tmp_path)["collected"][0]["rawExcerpt"] == "依頼への回答です"


def test_answer_rejected_by_a_stop_hook_is_not_collected(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.add(_peer(adapter.sent[0][1]))
    chat.say("assistant", "差し戻された回答です")
    chat.add({"type": "user", "isMeta": True, "message": {"content": "Stop hook feedback:\n直して"}})
    assert _collect(root, tmp_path)["collected"] == []


@pytest.mark.parametrize("quote", ["さっきの {} とは別件です", "{}\nとは別件です", "別件です\n\n{}"])
def test_quoting_the_request_id_does_not_move_the_answer(tmp_path, quote):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    marker = adapter.sent[0][1].splitlines()[-1]
    chat.say("user", quote.format(marker) if not quote.endswith("{}") else "前置き " + marker)
    chat.say("assistant", "依頼が届く前の話です")
    chat.add(_peer(adapter.sent[0][1]))
    chat.say("assistant", "依頼への回答です")
    chat.say("user", quote.format(marker))
    chat.say("assistant", "別件への回答です")
    assert _collect(root, tmp_path)["collected"][0]["rawExcerpt"] == "依頼への回答です"


def test_unsent_second_request_does_not_keep_the_first_answer_as_current(tmp_path):
    root, adapter, chat = _topic(tmp_path, "claude"), _Adapter("claude"), _Chat(tmp_path, "claude")
    _send(root, adapter)
    chat.add(_peer(adapter.sent[0][1]))
    chat.say("assistant", "1回目の回答です")
    _collect(root, tmp_path)
    assert _session(root)["collectedCount"] == 1
    _send(root, _Adapter("claude", reject=True), "2回目の依頼")
    assert _session(root)["collectedCount"] == 0


def test_text_that_cannot_be_sent_is_refused_before_anything_is_written(tmp_path):
    root = _topic(tmp_path, "claude")
    fine = {"topicSlug": "t1", "prompt": "p", "providers": ["claude"]}
    for bad in ({"prompt": "\ud800"}, {"providers": ["claude", "\ud800"]}, {"idempotencyKey": "\ud800"}):
        assert deck_bridge.preview_deck_dispatch(root, {**fine, **bad})["ok"] is False
    ok = {**fine, "dryRun": False, "reviewedDigest": "\ud800"}
    assert deck_bridge.enqueue_deck_dispatch(root, ok)["status_code"] == 409


def test_answer_without_a_sent_request_is_kept_but_marked(tmp_path):
    root, chat = _topic(tmp_path, "claude"), _Chat(tmp_path, "claude")
    chat.say("assistant", "手で頼んだ回答です")
    assert _collect(root, tmp_path)["collected"][0]["requestId"] is None
    session = _session(root)
    assert session["adoptGateReady"] is True and "依頼との対応は未確認" in session["adoptGateSummary"]
    # 送れずに手貼りへ回った依頼も、貼る人が ID の行を省くことがあるので同じ扱いにする
    _send(root, _Adapter("claude", reject=True))
    assert _collect(root, tmp_path)["collected"][0]["requestId"] is None


def test_live_send_needs_the_reviewed_recipient_and_text(tmp_path):
    root, adapter = _topic(tmp_path, "claude"), _Adapter("claude")
    payload = {"topicSlug": "t1", "prompt": "確認した本文", "providers": ["claude"]}
    shown = deck_bridge.preview_deck_dispatch(root, payload)
    assert shown["recipients"][0]["threadRef"] == SID["claude"]
    assert "確認した本文" in shown["recipients"][0]["instruction"]
    reg = AdapterRegistry(adapters={"claude": adapter})
    live = lambda **kw: deck_bridge.enqueue_deck_dispatch(root, {**payload, "dryRun": False, **kw}, registry=reg)
    digest = shown["reviewedDigest"]

    assert live()["status_code"] == 409
    assert live(reviewedDigest=digest, prompt="差し替えた本文")["status_code"] == 409
    assert live(reviewedDigest=digest, mode="レビュー")["status_code"] == 409
    assert live(reviewedDigest=digest, providers=["claude", "codex"])["status_code"] == 409
    bind_seat_session(root, "t1", provider="claude", thread_ref=SID["codex"])
    assert live(reviewedDigest=digest)["status_code"] == 409
    assert adapter.sent == []
    assert json.loads((root / "minutes/t1/journal.json").read_text())["invocations"] == {}

    bind_seat_session(root, "t1", provider="claude", thread_ref=SID["claude"])
    assert live(reviewedDigest=digest)["ok"] is True
    ref, text = adapter.sent[0]
    # 確認画面との違いは、送信時に決まる番号だけ
    head, _, _ = shown["recipients"][0]["instruction"].rpartition("[依頼ID: ")
    assert ref == SID["claude"] and text.startswith(head + "[依頼ID: deck-")


def test_preview_over_http_writes_nothing(tmp_path):
    root = _topic(tmp_path, "claude")
    before = sorted(str(p) for p in (root / "minutes").rglob("*"))
    server = deck_bridge.create_server(root, host="127.0.0.1", port=0, auth_token="tok")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        def post(body, token="tok"):
            return urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{server.server_address[1]}/api/dispatch-preview", data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json", "X-Roundtable-Token": token}), timeout=30)
        body = {"topicSlug": "t1", "prompt": "p", "providers": ["claude"]}
        assert json.loads(post(body).read())["reviewedDigest"]
        for bad, token, code in ((body, "no", 401), ({**body, "prompt": ""}, "tok", 400)):
            with pytest.raises(urllib.error.HTTPError) as err:
                post(bad, token)
            assert err.value.code == code
    finally:
        server.shutdown()
        server.server_close()
    assert sorted(str(p) for p in (root / "minutes").rglob("*")) == before
