import ael
import ael.impl
import ael.ref

ael.Invariant("send_at_most_once") {
    category = "safety"
    title = "予約した依頼は一度しか送らない"
    statement = "送る前に依頼の番号で台帳へ予約を書き、予約のある番号は、結果が不明でも途中で落ちた後でも送り直さない。"
    scope = [ref.component("app")]
}
impl.Bind(ref.invariant("send_at_most_once")) {
    verified_by = [
        impl.symbol("test_codex_frozen_send::test_crash_after_claim_cannot_send_again", purpose="予約の直後に落ちても、次の実行は送らない。")
        impl.symbol("test_codex_frozen_send::test_unknown_delivery_remains_collectable_and_cannot_send_again", purpose="届いたか不明な依頼は、もう一度頼んでも送らない。")
        impl.symbol("test_socket_handoff::test_uncertain_send_can_collect_but_never_resend", purpose="Claude 席でも、不明な依頼は回収だけできる。")
        impl.symbol("test_followup::test_claim_is_durable_and_never_repeats", purpose="追加の連絡も、予約は一度しか取れない。")
        impl.symbol("test_deck_bridge::test_duplicate_live_content_rejected_even_with_new_idempotency_key", purpose="Deck で同じラウンド・同じ宛先と本文を続けて実送信しても、予約で弾いて二度目は送らない。")
    ]
}

ael.Invariant("no_fallback_when_unknown") {
    category = "safety"
    title = "届いたか不明なら別の経路で送らない"
    statement = "送信の部品が「届いたか不明」と返したら、手貼りなど別の経路へ切り替えずに止まる。"
    scope = [ref.component("transport")]
}
impl.Bind(ref.invariant("no_fallback_when_unknown")) {
    verified_by = [
        impl.symbol("test_v02_relay::test_delivery_unknown_never_falls_back_to_tier3", purpose="不明なまま、手貼りの経路を呼ばない。")
        impl.symbol("test_roundtable_os_and_adapters::test_adapter_safe_fallback_and_no_retry_on_delivery_unknown", purpose="未送信なら手貼りへ移り、不明ならそこで止まる。")
        impl.symbol("test_v02_relay_grok::test_prompt_exit_or_error_raises_delivery_unknown_without_tier3_fallback", purpose="Grok 席で prompt 書込後に異常終了やエラーが起きても、届いたか不明として止め、手貼りへ切り替えない。")
    ]
}

ael.Invariant("stop_on_outside_edit") {
    category = "safety"
    title = "台帳の外の書き換えで止まる"
    statement = "議事録への統合、依頼の引き継ぎ、追加の連絡、Deck からの送信は、使うファイルが台帳の外から書き換えられていたら止まる。"
    scope = [ref.component("record"), ref.component("app")]
}
impl.Bind(ref.invariant("stop_on_outside_edit")) {
    verified_by = [
        impl.symbol("test_handoff::test_dirty_or_committed_tamper_blocks_delivery", purpose="依頼の書き換えは、コミット済みでも見つけて送らない。")
        impl.symbol("test_minutes::test_merge_fail_closed_on_tamper", purpose="議事録が書き換えられていたら統合しない。")
        impl.symbol("test_followup::test_tampered_message_blocks_claim", purpose="追加の連絡文が書き換えられていたら予約しない。")
        impl.symbol("test_deck_bridge::test_outside_tamper_on_seats_or_minutes_blocks_deck_dispatch", purpose="Deck の送信も seats.json や minutes.md が台帳外で書き換えられていたら送らずに止まる。")
    ]
}

ael.Invariant("never_write_other_repository") {
    category = "safety"
    title = "別のリポジトリへ書かない"
    statement = "議事録の保存先が別の Git リポジトリの中にある時は、その履歴も索引も変えずに止まる。"
    scope = [ref.component("record")]
}
impl.Bind(ref.invariant("never_write_other_repository")) {
    verified_by = [
        impl.symbol("test_ledger::test_rejects_enclosing_repo_without_touching_parent_history_or_index", purpose="親のリポジトリの履歴と索引が変わらない。")
    ]
}

ael.Invariant("speakers_stay_separate") {
    category = "safety"
    title = "人と AI の発言を混ぜない"
    statement = "記憶には、人、AI、システムのどれの発言かと出典を必ず残す。"
    scope = [ref.component("memory")]
}
impl.Bind(ref.invariant("speakers_stay_separate")) {
    verified_by = [
        impl.symbol("test_memory_db::test_human_ai_separation_and_source_uri_required", purpose="種類ごとに分かれ、出典の無い記録は断る。")
    ]
}
