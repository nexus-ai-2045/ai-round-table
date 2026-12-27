import ael
import ael.impl
import ael.ref

ael.Component("package") {
    title = "版番号"
    statement = "パッケージの版番号だけを持つ。"
    forbids = [
        ael.Forbid(ref.component("transport")) { reason = "どの部品からも読まれるので、ここを通ると禁止した依存をすり抜ける。" }
        ael.Forbid(ref.component("app")) { reason = "どの部品からも読まれるので、ここを通ると禁止した依存をすり抜ける。" }
        ael.Forbid(ref.component("memory")) { reason = "どの部品からも読まれるので、ここを通ると禁止した依存をすり抜ける。" }
    ]
}
impl.Bind(ref.component("package")) { owns = [impl.glob("roundtable/__init__.py")] }

ael.Component("record") {
    title = "議事録と台帳"
    statement = "議事録と台帳を Git に保存し、台帳の外からの書き換えを見つける。"
    forbids = [
        ael.Forbid(ref.component("transport")) { reason = "記録するだけの処理から、AI への送信に届いてはいけない。" }
        ael.Forbid(ref.component("memory")) { reason = "台帳は、記憶の索引が無くても読み書きできる。" }
        ael.Forbid(ref.component("app")) { reason = "台帳は、どの画面や入口からも同じ決まりで使う。" }
    ]
    preserves = [ref.invariant("stop_on_outside_edit"), ref.invariant("never_write_other_repository")]
}
impl.Bind(ref.component("record")) {
    owns = [
        impl.glob("roundtable/atomicio.py")
        impl.glob("roundtable/filelock.py")
        impl.glob("roundtable/journal.py")
        impl.glob("roundtable/ledger.py")
        impl.glob("roundtable/minutes.py")
        impl.glob("roundtable/packet.py")
        impl.glob("roundtable/paths.py")
        impl.glob("roundtable/schema.py")
    ]
}

ael.Component("transport") {
    title = "AI への送信"
    statement = "各 AI の会話へ依頼を届け、届いたか、届いていないか、不明かを返す。"
    forbids = [
        ael.Forbid(ref.component("memory")) { reason = "送信の成否は、記憶の中身で変わらない。" }
        ael.Forbid(ref.component("app")) { reason = "送ってよいかは呼び出し側が決め、送信の部品は判断しない。" }
    ]
    preserves = [ref.invariant("no_fallback_when_unknown")]
}
impl.Bind(ref.component("transport")) {
    owns = [
        impl.glob("roundtable/claude_socket.py")
        impl.glob("roundtable/relay.py")
        impl.glob("roundtable/relay_codex.py")
        impl.glob("roundtable/relay_grok.py")
        impl.glob("roundtable/relay_process.py")
        impl.glob("roundtable/relay_tier3.py")
        impl.glob("roundtable/seat_adapters.py")
    ]
}

ael.Component("reading") {
    title = "読むだけの処理"
    statement = "台帳と各 AI の会話記録を読み、画面に出す形へまとめる。"
    forbids = [
        ael.Forbid(ref.component("transport")) { reason = "見るだけの操作で、依頼が送られてはいけない。" }
        ael.Forbid(ref.component("app")) { reason = "読む処理から、送信を含む入口に届いてはいけない。" }
    ]
}
impl.Bind(ref.component("reading")) {
    owns = [
        impl.glob("roundtable/local_read.py")
        impl.glob("roundtable/read_model.py")
        impl.glob("roundtable/session_collector.py")
    ]
}

ael.Component("memory") {
    title = "記憶の索引"
    statement = "人、AI、システムの発言を分けて索引に入れ、出典付きで探す。"
    forbids = [
        ael.Forbid(ref.component("transport")) { reason = "検索や索引の更新で、依頼が送られてはいけない。" }
        ael.Forbid(ref.component("app")) { reason = "記憶の部品が入口に依存すると循環する。" }
    ]
    preserves = [ref.invariant("speakers_stay_separate")]
}
impl.Bind(ref.component("memory")) { owns = [impl.glob("roundtable/memory_db.py")] }

ael.Component("app") {
    title = "画面とコマンドの入口"
    statement = "画面、HTTP、コマンドの操作を受け、確認と予約を済ませてから送信を頼む。"
    preserves = [ref.invariant("send_at_most_once"), ref.invariant("stop_on_outside_edit")]
}
impl.Bind(ref.component("app")) {
    owns = [
        impl.glob("roundtable/*_bridge.py")
        impl.glob("roundtable/ai_profiles.py")
        impl.glob("roundtable/app.py")
        impl.glob("roundtable/app_actions.py")
        impl.glob("roundtable/cli.py")
        impl.glob("roundtable/codex_queue.py")
        impl.glob("roundtable/consensus.py")
        impl.glob("roundtable/doctor.py")
        impl.glob("roundtable/followup.py")
        impl.glob("roundtable/handoff.py")
        impl.glob("roundtable/neku_mode.py")
        impl.glob("roundtable/review_workflow.py")
        impl.glob("roundtable/roundtable_os.py")
        impl.glob("roundtable/watcher.py")
    ]
}
