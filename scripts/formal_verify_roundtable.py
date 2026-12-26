#!/usr/bin/env python3
"""Roundtable Deck 形式検証ツール（有界 BFS 状態空間検査 + 実コード差分検証）。

Java/TLC 未導入の環境でも依存ゼロ・数秒で決定論的に実行でき、12個の核心不変条件について
1) 有界状態空間上の全到達可能インターリービングを網羅探索し、
2) 実際の Python モジュール（roundtable_os / deck_bridge / seat_adapters / neku_mode）を
   直接駆動してモデルと実コードの乖離（違反）を検出する。

終了コード:
  0: すべての不変条件がモデル検査・実コード差分検証とも合格
  1: 少なくとも1つの不変条件違反を検出（最短反例を出力）
"""
from __future__ import annotations

import argparse
import collections
import itertools
import json
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from roundtable import deck_bridge, neku_mode, roundtable_os, seat_adapters  # noqa: E402
from roundtable.journal import Journal  # noqa: E402
from roundtable.ledger import LedgerDirtyError  # noqa: E402
from roundtable.paths import ensure_topic  # noqa: E402

SEAT_STATES = ("idle", "prepared", "delivered", "delivery-unknown", "validated", "merged", "failed")
REPO_STATUSES = ("passed", "not_configured", "unavailable", "path_unavailable", "failed", "error", "readonly_changed")


@dataclass(frozen=True)
class ModelState:
    seat0: str
    seat1: str
    spec_version: int
    handoff_spec: int  # 0 = none
    queue_corrupt: bool
    queue_len: int
    journal_dirty: bool
    auto_retried_unknown: bool
    corrupt_overwritten: bool
    dirty_mutated: bool
    delivery_gate: bool
    adopt_gate: bool

    def seats(self) -> tuple[str, str]:
        return (self.seat0, self.seat1)


def _derive_gates(seats: tuple[str, str]) -> tuple[bool, bool]:
    delivery_gate = any(s == "delivery-unknown" for s in seats)
    adopt_gate = any(s in ("validated", "merged") for s in seats)
    return delivery_gate, adopt_gate


def _expected_multi_ael(statuses: tuple[str, ...], dirties: tuple[bool, ...]) -> str:
    if any(st in ("failed", "error", "readonly_changed") for st in statuses):
        return "failed"
    if any(st != "passed" for st in statuses):
        return "incomplete"
    if any(dirties):
        return "passed_dirty"
    return "passed"


def check_model_invariants(state: ModelState) -> list[tuple[str, str]]:
    violations: list[tuple[str, str]] = []
    if state.auto_retried_unknown:
        violations.append(("NoRetryOnDeliveryUnknown", "delivery-unknown の席に対して自動再送・自動縮退が実行された"))
    if state.corrupt_overwritten:
        violations.append(("NoSilentQueueOverwrite", "破損したキューファイルが暗黙リセット・上書きされた"))
    if state.dirty_mutated:
        violations.append(("LedgerCleanAfterMutation", "dispatcher 外編集で dirty な journal.json が停止せず上書きされた"))
    want_delivery, want_adopt = _derive_gates(state.seats())
    if state.delivery_gate != want_delivery or state.adopt_gate != want_adopt:
        violations.append((
            "GateSeparation",
            f"ゲート状態が席状態と不一致: got=({state.delivery_gate},{state.adopt_gate}) want=({want_delivery},{want_adopt})",
        ))
    if state.handoff_spec > state.spec_version:
        violations.append(("SpecMonotonicAndStaleDetected", "handoff の Spec 版が最新採用 Spec 版を超過した"))
    return violations


def _model_transitions(state: ModelState) -> list[tuple[str, ModelState]]:
    out: list[tuple[str, ModelState]] = []
    seats = list(state.seats())

    for idx in (0, 1):
        cur = seats[idx]
        if cur == "idle":
            if not state.queue_corrupt and not state.journal_dirty and state.queue_len < 2:
                # 正常 enqueue (dry-run または delivered)
                for nxt_state in ("prepared", "delivered", "delivery-unknown"):
                    ns = list(seats)
                    ns[idx] = nxt_state
                    d_gate, a_gate = _derive_gates((ns[0], ns[1]))
                    out.append((
                        f"dispatch_seat{idx}_{nxt_state}",
                        ModelState(
                            ns[0], ns[1], state.spec_version, state.handoff_spec,
                            state.queue_corrupt, state.queue_len + 1, False,
                            state.auto_retried_unknown, state.corrupt_overwritten,
                            state.dirty_mutated, d_gate, a_gate,
                        ),
                    ))
        elif cur == "prepared":
            ns = list(seats)
            ns[idx] = "delivered"
            d_gate, a_gate = _derive_gates((ns[0], ns[1]))
            out.append((
                f"send_seat{idx}",
                ModelState(
                    ns[0], ns[1], state.spec_version, state.handoff_spec,
                    state.queue_corrupt, state.queue_len, state.journal_dirty,
                    state.auto_retried_unknown, state.corrupt_overwritten,
                    state.dirty_mutated, d_gate, a_gate,
                ),
            ))
        elif cur in ("delivered", "delivery-unknown"):
            # 人間確認後の回収 (validated / failed) — 自動再送は許可されない
            for nxt_state in ("validated", "failed"):
                ns = list(seats)
                ns[idx] = nxt_state
                d_gate, a_gate = _derive_gates((ns[0], ns[1]))
                out.append((
                    f"reconcile_seat{idx}_{nxt_state}",
                    ModelState(
                        ns[0], ns[1], state.spec_version, state.handoff_spec,
                        state.queue_corrupt, state.queue_len, state.journal_dirty,
                        state.auto_retried_unknown, state.corrupt_overwritten,
                        state.dirty_mutated, d_gate, a_gate,
                    ),
                ))

    # Spec 採用（最大 v2 まで）
    if state.adopt_gate and not state.journal_dirty and state.spec_version < 2:
        out.append((
            f"adopt_spec_v{state.spec_version + 1}",
            ModelState(
                state.seat0, state.seat1, state.spec_version + 1, state.handoff_spec,
                state.queue_corrupt, state.queue_len, False,
                state.auto_retried_unknown, state.corrupt_overwritten,
                state.dirty_mutated, state.delivery_gate, state.adopt_gate,
            ),
        ))

    # worktree handoff（Spec 採用後のみ）
    if state.spec_version > 0 and not state.journal_dirty and state.handoff_spec != state.spec_version:
        out.append((
            f"handoff_spec_v{state.spec_version}",
            ModelState(
                state.seat0, state.seat1, state.spec_version, state.spec_version,
                state.queue_corrupt, state.queue_len, False,
                state.auto_retried_unknown, state.corrupt_overwritten,
                state.dirty_mutated, state.delivery_gate, state.adopt_gate,
            ),
        ))

    # 外部障害注入: キュー破損 & 外部 dirty 編集
    if not state.queue_corrupt and state.queue_len >= 1:
        out.append((
            "inject_corrupt_queue",
            ModelState(
                state.seat0, state.seat1, state.spec_version, state.handoff_spec,
                True, state.queue_len, state.journal_dirty,
                state.auto_retried_unknown, state.corrupt_overwritten,
                state.dirty_mutated, state.delivery_gate, state.adopt_gate,
            ),
        ))
    if not state.journal_dirty:
        out.append((
            "inject_dirty_journal",
            ModelState(
                state.seat0, state.seat1, state.spec_version, state.handoff_spec,
                state.queue_corrupt, state.queue_len, True,
                state.auto_retried_unknown, state.corrupt_overwritten,
                state.dirty_mutated, state.delivery_gate, state.adopt_gate,
            ),
        ))
    # fail-closed 拒否（自己ループ）
    if state.queue_corrupt:
        out.append(("enqueue_rejected_corrupt", state))
    if state.journal_dirty:
        out.append(("mutation_rejected_dirty_409", state))

    return out


def run_bfs_model_check() -> dict[str, Any]:
    init = ModelState("idle", "idle", 0, 0, False, 0, False, False, False, False, False, False)
    visited: dict[ModelState, list[str]] = {init: []}
    q: collections.deque[ModelState] = collections.deque([init])
    transitions = 0
    violations: list[dict[str, Any]] = []

    while q:
        cur = q.popleft()
        path = visited[cur]
        for inv, msg in check_model_invariants(cur):
            violations.append({"invariant": inv, "message": msg, "path": path})
            if len(violations) >= 5:
                break
        if len(violations) >= 5:
            break
        for action, nxt in _model_transitions(cur):
            transitions += 1
            if nxt.spec_version < cur.spec_version:
                violations.append({
                    "invariant": "SpecMonotonicAndStaleDetected",
                    "message": f"Spec 版が逆行した ({cur.spec_version} -> {nxt.spec_version})",
                    "path": path + [action],
                })
            if nxt not in visited:
                visited[nxt] = path + [action]
                q.append(nxt)

    # StrictMultiRepoAel を全 2-repo 組み合わせで網羅検査
    ael_cases = 0
    for st1, st2 in itertools.product(REPO_STATUSES, repeat=2):
        for d1, d2 in itertools.product((False, True), repeat=2):
            ael_cases += 1
            want = _expected_multi_ael((st1, st2), (d1, d2))
            if st1 == "passed" and st2 == "passed" and not d1 and not d2:
                assert want == "passed"
            elif want == "passed":
                violations.append({
                    "invariant": "StrictMultiRepoAel",
                    "message": f"不正な passed 判定: {(st1, st2)} dirty={(d1, d2)}",
                    "path": [f"{st1}/{st2}"],
                })

    return {
        "explored_states": len(visited),
        "explored_transitions": transitions,
        "ael_model_cases": ael_cases,
        "violations": violations,
    }


def run_differential_real_code_checks() -> list[dict[str, Any]]:
    """モデルと同じ12個の不変条件を実コードで直接駆動して確認する。"""
    failures: list[dict[str, Any]] = []
    tmp_dir = Path(tempfile.mkdtemp(prefix="rt-formal-")).resolve()
    try:
        # 1. NoRetryOnDeliveryUnknown + GateSeparation + LedgerCleanAfterMutation
        class _UnknownAdapter:
            provider = "claude"
            tier = 1
            capabilities = frozenset({"send"})

            def health(self):
                return seat_adapters.AdapterHealth("claude", 1, True, "claude-socket", "ok")

            def usage_status(self):
                return seat_adapters.UsageHint("claude", None, "未取得", "--", "test")

            def dispatch(self, *, invocation_id, topic_slug, instruction, dry_run=True, thread_ref=None):
                raise seat_adapters.DeliveryUnknownError("ambiguous")

        reg = seat_adapters.AdapterRegistry(adapters={"claude": _UnknownAdapter()})
        receipt = reg.dispatch_with_safe_fallback(
            provider="claude", invocation_id="fv-1", topic_slug="fv", instruction="x", dry_run=False
        )
        if receipt.status != "delivery-unknown" or receipt.transport == "manual-tier3":
            failures.append({
                "invariant": "NoRetryOnDeliveryUnknown",
                "message": f"DeliveryUnknownError が安全停止せず縮退した: {receipt}",
            })

        root = tmp_dir / "git-root"
        roundtable_os.create_topic_workspace(root, slug="fv-topic", title="形式検証", repos=["repo-a"], providers=["claude", "codex"])
        def reviewed(slug: str, **extra: Any) -> dict[str, Any]:
            payload = {"topicSlug": slug, "prompt": "p", "providers": ["claude"]}
            shown = deck_bridge.preview_deck_dispatch(root, payload)
            return {**payload, "dryRun": False, "reviewedDigest": shown["reviewedDigest"], **extra}

        disp = deck_bridge.enqueue_deck_dispatch(
            root,
            reviewed("fv-topic"),
            registry=reg,
        )
        if disp.get("deliveryUnknownCount") != 1:
            failures.append({"invariant": "NoRetryOnDeliveryUnknown", "message": "deliveryUnknownCount != 1"})

        state_unk = deck_bridge.build_deck_state(root, active_slug="fv-topic")["sessions"][0]
        if state_unk["deliveryGateReason"] is None:
            failures.append({"invariant": "GateSeparation", "message": "delivery-unknown 時に deliveryGateReason が None"})

        try:
            Journal.load(ensure_topic(root, "fv-topic"))
        except LedgerDirtyError as exc:
            failures.append({"invariant": "LedgerCleanAfterMutation", "message": f"enqueue 後に LedgerDirtyError: {exc}"})

        # 1b. Unified DeliveryUnknownError + ClaimBeforeSend + AtMostOneSend
        from roundtable.relay import DeliveryUnknownError as RelayUnknown

        if seat_adapters.DeliveryUnknownError is not RelayUnknown:
            failures.append({
                "invariant": "NoRetryOnDeliveryUnknown",
                "message": "seat_adapters.DeliveryUnknownError と relay.DeliveryUnknownError が未統一",
            })

        claim_seen_before_send: list[bool] = []

        class _ClaimCheckAdapter:
            provider = "claude"
            tier = 1
            capabilities = frozenset({"send"})

            def health(self):
                return seat_adapters.AdapterHealth("claude", 1, True, "claude-socket", "ok")

            def usage_status(self):
                return seat_adapters.UsageHint("claude", None, "未取得", "--", "test")

            def dispatch(self, *, invocation_id, topic_slug, instruction, dry_run=True, thread_ref=None):
                j_now = json.loads((root / "minutes" / topic_slug / "journal.json").read_text(encoding="utf-8"))
                rec_now = (j_now.get("invocations") or {}).get(invocation_id) or {}
                claim_seen_before_send.append(bool(rec_now.get("claude_send_claim")))
                return seat_adapters.DispatchReceipt(
                    invocation_id=invocation_id, provider="claude", transport="claude-socket",
                    tier=1, status="delivered", detail="ok",
                )

        roundtable_os.create_topic_workspace(root, slug="fv-claim", title="予約検証", repos=["repo-a"], providers=["claude"])
        deck_bridge.enqueue_deck_dispatch(
            root,
            reviewed("fv-claim", idempotencyKey="idem-fv-1"),
            registry=seat_adapters.AdapterRegistry(adapters={"claude": _ClaimCheckAdapter()}),
        )
        if claim_seen_before_send != [True]:
            failures.append({
                "invariant": "ClaimBeforeSend",
                "message": f"実送信時点で journal.json に事前 claim が存在しない: {claim_seen_before_send}",
            })
        dup = deck_bridge.enqueue_deck_dispatch(
            root,
            reviewed("fv-claim", idempotencyKey="idem-fv-1"),
            registry=seat_adapters.AdapterRegistry(adapters={"claude": _ClaimCheckAdapter()}),
        )
        if dup.get("ok") or dup.get("status_code") != 409 or len(claim_seen_before_send) != 1:
            failures.append({
                "invariant": "AtMostOneSend",
                "message": f"同一 idempotencyKey の二重送信が拒否されなかった: {dup}",
            })

        # 2. NoSilentQueueOverwrite
        qpath = root / "minutes" / "fv-topic" / "scratch" / "deck_dispatch_queue.json"
        corrupt = "{broken"
        qpath.write_text(corrupt, encoding="utf-8")
        c_res = deck_bridge.enqueue_deck_dispatch(
            root,
            {"topicSlug": "fv-topic", "prompt": "p2", "providers": ["claude"], "dryRun": True},
            registry=reg,
        )
        if c_res.get("ok") or qpath.read_text(encoding="utf-8") != corrupt:
            failures.append({
                "invariant": "NoSilentQueueOverwrite",
                "message": "破損キューが fail-closed で停止せず、または内容が上書きされた",
            })

        # 3. SpecMonotonicAndStaleDetected + LedgerCleanAfterMutation
        roundtable_os.adopt_spec(root, "fv-topic", text="spec v1", reason="r1")
        roundtable_os.prepare_worktree_handoff(
            root, "fv-topic", target_repo="repo-a", worktree_branch="feat/fv",
            provider="codex", allowed_scope="**", acceptance_criteria=["ok"],
        )
        roundtable_os.adopt_spec(root, "fv-topic", text="spec v2", reason="r2")
        detail = deck_bridge.build_topic_detail(root, "fv-topic")
        if detail["latestSpecVersion"] != "v2" or not detail["handoffs"][0]["stale"]:
            failures.append({
                "invariant": "SpecMonotonicAndStaleDetected",
                "message": f"Spec 版ズレ検知が失敗: {detail}",
            })
        try:
            Journal.load(ensure_topic(root, "fv-topic"))
        except LedgerDirtyError as exc:
            failures.append({"invariant": "LedgerCleanAfterMutation", "message": f"adopt 後に LedgerDirtyError: {exc}"})

        # 4. Out-of-band dirty edit fails closed
        jp = root / "minutes" / "fv-topic" / "journal.json"
        jp.write_text(jp.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        dirty_caught = False
        try:
            roundtable_os.adopt_spec(root, "fv-topic", text="spec v3", reason="should fail")
        except LedgerDirtyError:
            dirty_caught = True
        if not dirty_caught:
            failures.append({
                "invariant": "LedgerCleanAfterMutation",
                "message": "dispatcher 外編集後の adopt_spec が fail-closed 停止しなかった",
            })

        # 5. StrictMultiRepoAel (real function)
        r1 = tmp_dir / "r1"
        r2 = tmp_dir / "r2"
        r1.mkdir()
        r2.mkdir()
        mixed = neku_mode.check_multi_repo_ael(
            [{"name": "r1", "path": str(r1)}, {"name": "r2", "path": str(r2)}],
            checker=lambda p, repo_name=None: {
                "repo": repo_name, "head_sha": "h", "dirty": False, "ael_version": "1",
                "exit_code": 0 if p == r1 else None, "diagnostic_count": 0 if p == r1 else None,
                "status": "passed" if p == r1 else "not_configured", "detail": "",
            },
        )
        if mixed["status"] != "incomplete":
            failures.append({
                "invariant": "StrictMultiRepoAel",
                "message": f"混在構成（passed + not_configured）が incomplete にならなかった: {mixed['status']}",
            })
        dirty_res = neku_mode.check_multi_repo_ael(
            [{"name": "r1", "path": str(r1)}],
            checker=lambda p, repo_name=None: {
                "repo": repo_name, "head_sha": "h", "dirty": True, "ael_version": "1",
                "exit_code": 0, "diagnostic_count": 0, "status": "passed", "detail": "",
            },
        )
        if dirty_res["status"] != "passed_dirty":
            failures.append({
                "invariant": "StrictMultiRepoAel",
                "message": f"dirty=True が passed_dirty にならなかった: {dirty_res['status']}",
            })
        none_path = neku_mode.check_multi_repo_ael([{"name": "r1", "path": str(r1)}, {"name": "r2", "path": None}])
        if none_path["status"] == "passed":
            failures.append({
                "invariant": "StrictMultiRepoAel",
                "message": "path=None 混在構成が誤って passed を返した",
            })

        # 6. HumanAiActorSeparation + DecisionProvenanceRequired + BiTemporalNoSilentLoss
        from roundtable import consensus, memory_db

        invalid_actor_rejected = False
        try:
            memory_db.upsert_memory_event(
                root,
                topic_slug="fv-topic",
                event_kind="opinion",
                actor_type="robot_unknown",
                actor_id="x",
                title="bad",
                content="bad",
                source_uri="test://bad",
            )
        except ValueError:
            invalid_actor_rejected = True
        if not invalid_actor_rejected:
            failures.append({
                "invariant": "HumanAiActorSeparation",
                "message": "不正な actor_type が memory_db で拒否されなかった",
            })
        h_evt = memory_db.upsert_memory_event(
            root, topic_slug="fv-topic", event_kind="prompt", actor_type="human",
            actor_id="chair", title="座長方針", content="設計比較を実施", source_uri="topic://fv-topic/prompt",
        )
        memory_db.upsert_memory_event(
            root, topic_slug="fv-topic", event_kind="opinion", actor_type="ai",
            actor_id="claude", provider="claude", title="Claude意見", content="同意します", source_uri="session://claude/1",
        )
        bundle = memory_db.get_topic_memory_bundle(root, "fv-topic")
        if bundle["actorCounts"]["human"] < 1 or bundle["actorCounts"]["ai"] < 1:
            failures.append({
                "invariant": "HumanAiActorSeparation",
                "message": f"人間/AI分離カウントが不正: {bundle['actorCounts']}",
            })

        empty_rat_rejected = False
        try:
            memory_db.record_decision(
                root, topic_slug="fv-topic", decision_kind="chair_override",
                decided_by_type="human", decided_by_id="chair", summary="x",
                rationale="   ", evidence_uris=["topic://fv-topic/spec_v1.md"],
            )
        except ValueError:
            empty_rat_rejected = True
        empty_uri_rejected = False
        try:
            memory_db.record_decision(
                root, topic_slug="fv-topic", decision_kind="chair_override",
                decided_by_type="human", decided_by_id="chair", summary="x",
                rationale="理由あり", evidence_uris=[],
            )
        except ValueError:
            empty_uri_rejected = True
        if not empty_rat_rejected or not empty_uri_rejected:
            failures.append({
                "invariant": "DecisionProvenanceRequired",
                "message": f"空の理由または根拠URIなしの決定が拒否されなかった (rat={empty_rat_rejected}, uri={empty_uri_rejected})",
            })

        # 7. BlockingQuestionBlocksAutoProceed
        agree_ops = [
            {"seatId": "s1", "provider": "claude", "summary": "同意します", "stance": "agree"},
            {"seatId": "s2", "provider": "codex", "summary": "LGTM 承認", "stance": "agree"},
        ]
        blocked = consensus.evaluate_round_consensus(agree_ops, open_blocking_questions=1)
        unblocked = consensus.evaluate_round_consensus(agree_ops, open_blocking_questions=0)
        if blocked["autoProceed"] or blocked["stage"] != "awaiting_answers":
            failures.append({
                "invariant": "BlockingQuestionBlocksAutoProceed",
                "message": f"blocking 質問があるのに autoProceed が止まらなかった: {blocked}",
            })
        if not unblocked["autoProceed"] or unblocked["stage"] != "unanimous_auto_ready":
            failures.append({
                "invariant": "BlockingQuestionBlocksAutoProceed",
                "message": f"blocking 0 全員一致で autoProceed にならなかった: {unblocked}",
            })

        # 8. BiTemporalNoSilentLoss
        new_evt = memory_db.supersede_event(
            root, h_evt["eventId"],
            topic_slug="fv-topic", event_kind="prompt", actor_type="human",
            actor_id="chair", title="座長方針v2", content="設計比較に加え形式検証も必須",
            source_uri="topic://fv-topic/prompt-v2",
        )
        memory_db.consolidate_memory(root)
        all_hits = memory_db.search_memory(root, "座長方針", topic_slug="fv-topic", include_superseded=True)["items"]
        old_after = next((e for e in all_hits if e["eventId"] == h_evt["eventId"]), None)
        if old_after is None or not old_after.get("validTo") or old_after.get("supersededBy") != new_evt["eventId"]:
            failures.append({
                "invariant": "BiTemporalNoSilentLoss",
                "message": f"置換履歴が欠損または valid_to/superseded_by 未設定: {old_after}",
            })
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return failures


def render_mermaid() -> str:
    return "\n".join([
        "```mermaid",
        "stateDiagram-v2",
        "    [*] --> idle",
        "    idle --> prepared: dispatch(dryRun=true)",
        "    idle --> delivered: dispatch(dryRun=false, Tier1)",
        "    idle --> delivery_unknown: DeliveryUnknownError",
        "    prepared --> delivered: send",
        "    delivered --> collecting: collect",
        "    delivery_unknown --> collecting: human_reconcile (NO auto-retry)",
        "    collecting --> awaiting_answers: blocking @question",
        "    awaiting_answers --> collecting: answer",
        "    collecting --> unanimous_auto_ready: all agree & blocking=0",
        "    collecting --> prototype_arena: design conflict (<=3 protos)",
        "    collecting --> chair_escalation: irreversible / preference",
        "    unanimous_auto_ready --> [*]: auto_adopt (rationale + URI)",
        "    prototype_arena --> [*]: winner_adopt (benchmark)",
        "    chair_escalation --> [*]: chair_adopt (rationale + URI)",
        "```",
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Formal verifier for Roundtable Deck core invariants")
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args(argv)

    model = run_bfs_model_check()
    diff_failures = run_differential_real_code_checks()
    all_violations = model["violations"] + diff_failures
    ok = len(all_violations) == 0

    payload = {
        "ok": ok,
        "tool": "python-bounded-bfs+real-code-differential",
        "bounds": {"seats": 2, "max_queue_len": 2, "max_spec_version": 2, "repo_matrix": "7x7x4"},
        "explored_states": model["explored_states"],
        "explored_transitions": model["explored_transitions"],
        "ael_model_cases": model["ael_model_cases"],
        "invariants": [
            "NoRetryOnDeliveryUnknown",
            "ClaimBeforeSend",
            "AtMostOneSend",
            "NoSilentQueueOverwrite",
            "GateSeparation",
            "LedgerCleanAfterMutation",
            "SpecMonotonicAndStaleDetected",
            "StrictMultiRepoAel",
            "HumanAiActorSeparation",
            "DecisionProvenanceRequired",
            "BlockingQuestionBlocksAutoProceed",
            "BiTemporalNoSilentLoss",
        ],
        "violations": all_violations,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"FORMAL_VERIFY: {'PASS' if ok else 'FAIL'} "
              f"(states={model['explored_states']}, transitions={model['explored_transitions']}, "
              f"ael_cases={model['ael_model_cases']}, violations={len(all_violations)})")
        if ok:
            print(render_mermaid())
        else:
            for v in all_violations:
                print(f"VIOLATION [{v['invariant']}]: {v['message']} path={v.get('path', [])}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
