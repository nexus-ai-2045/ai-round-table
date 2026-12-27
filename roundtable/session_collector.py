"""Claude / Codex / Antigravity のローカル JSONL セッション読取り発見・回答要約収集。

外部 CLI の保存ディレクトリは常に read-only で参照し、個人ホームの絶対パスは
SSOT や API 応答へ露出させず、UUID と要約・要点だけを取り出す。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .atomicio import atomic_write
from .filelock import FileLock
from .paths import topic_dir, validate_slug

_UUID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")
_MAX_SCAN_BYTES = 2 * 1024 * 1024


def request_line(invocation_id: str) -> str:
    """実送信の本文の末尾に付け、会話記録の中で依頼を見つけるための行。"""
    return f"[依頼ID: {invocation_id}]"


def latest_request(invocations: Any, participant: str) -> tuple[str, bool] | None:
    """席への最新の依頼 (ID, 送ったか)。送達不明も、届いた恐れがあるので送った側に数える。

    台帳は作った順に並ぶ。最新の依頼が本文に ID の行を持たない物 (コマンドからの依頼など) なら、
    それより前の依頼への回答を今の回答と言えないので None を返す。
    """
    found = [
        (inv_id, rec)
        for inv_id, rec in (invocations.items() if isinstance(invocations, dict) else ())
        if isinstance(rec, dict) and rec.get("participant") == participant
    ]
    if not found or not found[-1][1].get("requested_at"):
        return None
    inv_id, rec = found[-1]
    claimed = any(key.endswith("_send_claim") for key in rec)
    return inv_id, claimed or rec.get("state") not in ("prepared", "failed")


class _AnswerFinder:
    """会話から最後の回答を拾う。

    marker があれば、それを末尾の行に持つ最初の発言から、次の発言までの、作業を終えた回答に限る。
    作業途中の発言は、前の作業の続きのこともあるので回答に数えない。
    """

    _WAITING, _ACTIVE, _CLOSED = range(3)

    def __init__(self, marker: str | None) -> None:
        self.state = self._WAITING
        self.text = ""
        self.draft: tuple[Any, str] | None = None
        # 引用と区別するため、依頼の末尾に単独の行である時だけ認める (後ろは送信時の包みの閉じタグまで)
        self.request = marker and re.compile(
            rf"^{re.escape(marker)}\s*(?:</cross-session-message>|\Z)", re.MULTILINE
        )

    def user(self, text: str) -> None:
        if self.request is None or not text.strip():
            return
        if self.state == self._ACTIVE:
            self.state = self._CLOSED
        elif self.state == self._WAITING and self.request.search(text):
            self.state = self._ACTIVE

    def rejected(self) -> None:
        """直前の回答が差し戻された。直した回答を待つ。"""
        if self.state == self._ACTIVE:
            self.text, self.draft = "", None

    def assistant(self, text: str, *, working: bool = False) -> None:
        if self.request is not None and self.state != self._ACTIVE:
            return
        self.draft = None
        if self.request is not None and working:
            self.text = ""
        elif text.strip():
            self.text = text

    def claude(self, message: dict[str, Any], *, error: bool) -> None:
        """Claude の発言。本文が書きかけ (null) で残り、完了だけが同じ id で後から届くことがある。"""
        text = _extract_text_from_content(message.get("content"))
        if self.request is None:
            self.assistant(text)
            return
        if error:
            return
        stop, api_id = message.get("stop_reason", "end_turn"), message.get("id")
        if stop not in (None, "tool_use") and not text.strip() and self.draft and self.draft[0] == api_id:
            text = self.draft[1]
        self.assistant(text, working=stop in (None, "tool_use"))
        if stop is None and api_id and text.strip():
            self.draft = (api_id, text)


# 送信元の印なしで、発言の形で差し込まれる物
_CLAUDE_NOTICE_PREFIXES = ("<ci-monitor-event>", "<local-command-")


def _is_claude_turn(kind: Any, text: str, *, meta: bool) -> bool:
    """人か別セッションからの発言か。通知や子エージェントの報告は、今の依頼の続きとして扱う。"""
    if kind == "peer":
        return "<cross-session-message" in text
    if kind is None and text.lstrip().startswith(_CLAUDE_NOTICE_PREFIXES):
        return False
    return kind in (None, "human") and not meta


# Codex が発言の形で差し込む物。依頼の区切りにしない
_CODEX_NOTICE_PREFIXES = ("<subagent_notification", "<send_user_message_question_reply", "<skill", "<external_")


def _strip_markdown_links(text: str) -> str:
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)


def _clean_text(raw: str, max_len: int = 220) -> str:
    text = re.sub(r"```.*?```", " ", raw, flags=re.DOTALL)
    text = _strip_markdown_links(text)
    text = re.sub(r"[#>*`_~]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def make_tldr(raw: str, max_len: int = 72) -> str:
    """回答本文から 1 行の超要約（一言で言うと）を抽出する。"""
    no_code = re.sub(r"```.*?```", "\n", raw, flags=re.DOTALL)
    candidate = ""
    for line in no_code.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#") or stripped.startswith("---") or stripped.startswith("|"):
            continue
        stripped = re.sub(r"^([-*•]|\d+\.)\s+", "", stripped)
        cleaned = _clean_text(stripped, max_len=max_len * 2)
        if len(cleaned) >= 6:
            candidate = cleaned
            break
    if not candidate:
        candidate = _clean_text(no_code, max_len=max_len * 2)
    if not candidate:
        return ""
    if len(candidate) > max_len:
        cut = candidate.find("。")
        if 8 <= cut < max_len:
            return candidate[: cut + 1]
        return candidate[: max_len - 1].rstrip() + "…"
    return candidate


def _is_codex_wrapper_text(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    prefixes = (
        "<environment_context",
        "<INSTRUCTIONS",
        "<turn_aborted",
        "<permissions",
        "# AGENTS.md instructions",
        "<user_instructions",
    )
    return stripped.startswith(prefixes)


def _clean_antigravity_user_text(raw: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, flags=re.DOTALL)
    if m:
        return m.group(1).strip()
    cleaned = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", " ", raw, flags=re.DOTALL)
    cleaned = re.sub(r"<CONTEXT_SUMMARY>.*?</CONTEXT_SUMMARY>", " ", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<USER_REQUEST>|</USER_REQUEST>", " ", cleaned)
    return cleaned.strip()


def _extract_key_points(raw: str, limit: int = 3) -> list[str]:
    points: list[str] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^([-*•]|\d+\.)\s+", stripped):
            cleaned = _clean_text(re.sub(r"^([-*•]|\d+\.)\s+", "", stripped), max_len=110)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                points.append(cleaned)
        if len(points) >= limit:
            break
    if not points:
        summary = _clean_text(raw, max_len=140)
        if summary:
            points.append(summary)
    return points


def _read_bounded_lines(path: Path, max_bytes: int = _MAX_SCAN_BYTES) -> list[str]:
    size = path.stat().st_size
    with path.open("rb") as fh:
        if size > max_bytes:
            fh.seek(size - max_bytes)
            chunk = fh.read()
            lines = chunk.splitlines()[1:]  # 先頭の見切れ行を落とす
        else:
            lines = fh.read().splitlines()
    out: list[str] = []
    for raw in lines:
        try:
            out.append(raw.decode("utf-8", errors="replace"))
        except Exception:
            continue
    return out


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()


def _extract_text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") in ("text", "output_text", "input_text"):
                txt = item.get("text")
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt)
        return "\n".join(parts)
    return ""


def _parse_claude_jsonl(path: Path, marker: str | None = None) -> dict[str, Any] | None:
    m = _UUID_RE.search(path.stem)
    if not m:
        return None
    session_id = m.group(1).lower()
    cwd = ""
    first_user = ""
    answer = _AnswerFinder(marker)
    last_ts = ""

    for line in _read_bounded_lines(path):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if not cwd and isinstance(obj.get("cwd"), str):
            cwd = obj["cwd"]
        ts = obj.get("timestamp")
        if isinstance(ts, str) and ts:
            last_ts = ts
        msg_type = obj.get("type")
        message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        if msg_type == "user":
            txt = _extract_text_from_content(message.get("content"))
            if txt.strip() and not first_user:
                first_user = txt
            origin = obj.get("origin") if isinstance(obj.get("origin"), dict) else {}
            meta = obj.get("isMeta") is True
            if meta and txt.startswith("Stop hook feedback:"):
                answer.rejected()
            elif obj.get("isCompactSummary") is not True and _is_claude_turn(origin.get("kind"), txt, meta=meta):
                answer.user(txt)
        elif msg_type == "attachment":
            # 作業中の席に届いた依頼は、発言ではなく順番待ちとして残る
            queued = obj.get("attachment") if isinstance(obj.get("attachment"), dict) else {}
            origin = queued.get("origin") if isinstance(queued.get("origin"), dict) else {}
            txt = _extract_text_from_content(queued.get("prompt"))
            if queued.get("type") == "queued_command" and _is_claude_turn(origin.get("kind"), txt, meta=False):
                answer.user(txt)
        elif msg_type == "assistant":
            answer.claude(message, error=obj.get("isApiErrorMessage") is True)

    last_assistant = answer.text
    repo_name = Path(cwd).name if cwd else ""
    return {
        "provider": "claude",
        "threadRef": session_id,
        "repoName": repo_name,
        "title": _clean_text(first_user, max_len=70) or f"Claude ({session_id[:8]})",
        "latestText": last_assistant,
        "latestSnippet": _clean_text(last_assistant, max_len=160) if last_assistant else "",
        "updatedAt": last_ts or _mtime_iso(path),
        "_mtime": path.stat().st_mtime,
    }


def _parse_codex_jsonl(path: Path, marker: str | None = None) -> dict[str, Any] | None:
    m = _UUID_RE.search(path.stem)
    session_id = m.group(1).lower() if m else ""
    cwd = ""
    first_user = ""
    answer = _AnswerFinder(marker)
    last_ts = ""

    for line in _read_bounded_lines(path):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        ts = obj.get("timestamp")
        if isinstance(ts, str) and ts:
            last_ts = ts
        ev_type = obj.get("type")
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        if ev_type == "session_meta":
            if not session_id and isinstance(payload.get("id"), str):
                mm = _UUID_RE.search(payload["id"])
                if mm:
                    session_id = mm.group(1).lower()
            if not cwd and isinstance(payload.get("cwd"), str):
                cwd = payload["cwd"]
        elif ev_type == "response_item":
            role = payload.get("role")
            txt = _extract_text_from_content(payload.get("content"))
            if role == "user" and not _is_codex_wrapper_text(txt):
                first_user = first_user or txt
                if not txt.lstrip().startswith(_CODEX_NOTICE_PREFIXES):
                    answer.user(txt)
            elif role == "assistant":
                answer.assistant(txt, working=payload.get("phase") == "commentary")
        elif ev_type == "event_msg" and payload.get("type") == "agent_message":
            msg = payload.get("message")
            if isinstance(msg, str):
                answer.assistant(msg, working=payload.get("phase") == "commentary")

    if not session_id:
        return None
    last_assistant = answer.text
    repo_name = Path(cwd).name if cwd else ""
    return {
        "provider": "codex",
        "threadRef": session_id,
        "repoName": repo_name,
        "title": _clean_text(first_user, max_len=70) or f"Codex ({session_id[:8]})",
        "latestText": last_assistant,
        "latestSnippet": _clean_text(last_assistant, max_len=160) if last_assistant else "",
        "updatedAt": last_ts or _mtime_iso(path),
        "_mtime": path.stat().st_mtime,
    }


def _parse_antigravity_jsonl(path: Path, marker: str | None = None) -> dict[str, Any] | None:
    # <brain>/<uuid>/.system_generated/logs/transcript.jsonl
    try:
        conv_dir = path.parents[2]
    except IndexError:
        return None
    m = _UUID_RE.fullmatch(conv_dir.name)
    if not m:
        return None
    session_id = m.group(1).lower()
    first_user = ""
    answer = _AnswerFinder(marker)
    last_ts = ""

    for line in _read_bounded_lines(path):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        ts = obj.get("timestamp") or obj.get("ts") or obj.get("created_at")
        if isinstance(ts, str) and ts:
            last_ts = ts
        source = str(obj.get("source") or "").upper()
        ev_type = str(obj.get("type") or "").upper()
        role = str(obj.get("role") or obj.get("sender") or "").lower()
        raw_content = obj.get("content") if obj.get("content") is not None else obj.get("text")
        txt = _extract_text_from_content(raw_content)
        if not txt.strip():
            continue
        if source == "USER_EXPLICIT" or ev_type == "USER_INPUT" or role in ("user", "human"):
            cleaned_user = _clean_antigravity_user_text(txt)
            first_user = first_user or cleaned_user
            answer.user(cleaned_user)
        elif (source == "MODEL" and ev_type == "PLANNER_RESPONSE") or role in ("assistant", "model", "ai", "response"):
            answer.assistant(txt)

    last_assistant = answer.text
    return {
        "provider": "antigravity",
        "threadRef": session_id,
        "repoName": "",
        "title": _clean_text(first_user, max_len=70) or f"Antigravity ({session_id[:8]})",
        "latestText": last_assistant,
        "latestSnippet": _clean_text(last_assistant, max_len=160) if last_assistant else "",
        "updatedAt": last_ts or _mtime_iso(path),
        "_mtime": path.stat().st_mtime,
    }


def _iter_recent_files(root: Path, pattern: str, max_files: int = 80) -> list[Path]:
    if not root.is_dir():
        return []
    files = [p for p in root.glob(pattern) if p.is_file() and not p.is_symlink()]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[:max_files]


def discover_local_sessions(
    *,
    claude_projects_dir: Path | None = None,
    codex_sessions_dir: Path | None = None,
    antigravity_brain_dir: Path | None = None,
    repo_filter: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """ローカルの Claude / Codex / Antigravity セッションを read-only で発見する。"""
    home = Path.home()
    c_dir = claude_projects_dir or (home / ".claude" / "projects")
    x_dir = codex_sessions_dir or (home / ".codex" / "sessions")
    a_dir = antigravity_brain_dir or (home / ".gemini" / "antigravity" / "brain")

    candidates: list[dict[str, Any]] = []
    for path in _iter_recent_files(c_dir, "*/*.jsonl", max_files=40):
        item = _parse_claude_jsonl(path)
        if item:
            candidates.append(item)
    for path in _iter_recent_files(x_dir, "*/*/*/rollout-*.jsonl", max_files=40):
        item = _parse_codex_jsonl(path)
        if item:
            candidates.append(item)
    for path in _iter_recent_files(a_dir, "*/.system_generated/logs/transcript.jsonl", max_files=40):
        item = _parse_antigravity_jsonl(path)
        if item:
            candidates.append(item)

    needle = (repo_filter or "").strip().lower()
    if needle:
        candidates = [
            c for c in candidates
            if not c["repoName"]
            or needle in c["repoName"].lower()
            or needle in c["title"].lower()
        ]

    candidates.sort(key=lambda c: c.get("_mtime", 0.0), reverse=True)
    out: list[dict[str, Any]] = []
    for c in candidates[: max(1, min(limit, 100))]:
        out.append({
            "provider": c["provider"],
            "threadRef": c["threadRef"],
            "repoName": c["repoName"],
            "title": c["title"],
            "latestSnippet": c["latestSnippet"],
            "updatedAt": c["updatedAt"],
        })
    return out


def extract_latest_assistant_response(
    provider: str,
    thread_ref: str,
    *,
    marker: str | None = None,
    claude_projects_dir: Path | None = None,
    codex_sessions_dir: Path | None = None,
    antigravity_brain_dir: Path | None = None,
) -> dict[str, Any] | None:
    """指定 provider + UUID の最新アシスタント回答要点とハッシュを read-only 抽出する。"""
    m = _UUID_RE.fullmatch(thread_ref.strip())
    if not m:
        return None
    target_id = m.group(1).lower()
    home = Path.home()
    prov = provider.strip().lower()
    parsed: dict[str, Any] | None = None

    if prov == "claude":
        c_dir = claude_projects_dir or (home / ".claude" / "projects")
        if c_dir.is_dir():
            matches = list(c_dir.glob(f"*/{target_id}.jsonl"))
            if matches:
                parsed = _parse_claude_jsonl(matches[0], marker)
    elif prov == "codex":
        x_dir = codex_sessions_dir or (home / ".codex" / "sessions")
        if x_dir.is_dir():
            matches = list(x_dir.glob(f"*/*/*/rollout-*{target_id}*.jsonl"))
            if matches:
                parsed = _parse_codex_jsonl(matches[0], marker)
    elif prov == "antigravity":
        a_dir = antigravity_brain_dir or (home / ".gemini" / "antigravity" / "brain")
        candidate = a_dir / target_id / ".system_generated" / "logs" / "transcript.jsonl"
        if candidate.is_file():
            parsed = _parse_antigravity_jsonl(candidate, marker)

    if not parsed or not parsed.get("latestText"):
        return None

    raw_text = str(parsed["latestText"])
    return {
        "provider": prov,
        "threadRef": target_id,
        "title": parsed["title"],
        "tldr": make_tldr(raw_text),
        "summary": _clean_text(raw_text, max_len=220),
        "rawExcerpt": raw_text[:4000],
        "keyPoints": _extract_key_points(raw_text, limit=3),
        "updatedAt": parsed["updatedAt"],
        "responseSha256": hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
    }


def compute_comparison_notes(collected: list[dict[str, Any]]) -> list[str]:
    if len(collected) < 2:
        return []
    notes: list[str] = []
    for item in collected[:4]:
        lead = (item.get("keyPoints") or [item.get("summary") or ""])[0]
        if lead:
            notes.append(f"[{item['provider']}] {lead}")
    return notes


def collect_topic_responses(
    root: Path,
    slug: str,
    *,
    claude_projects_dir: Path | None = None,
    codex_sessions_dir: Path | None = None,
    antigravity_brain_dir: Path | None = None,
) -> dict[str, Any]:
    """議題 seats.json に紐付いた各ローカルセッションの回答要点を収集・保存する。

    送った依頼がある席は、その依頼 ID の後の回答だけを拾い、まだ無ければ pending に載せる。
    手貼りの依頼は ID の行が省かれうるので、見つからなければ最新の回答を requestId なしで拾う。
    """
    clean_slug = validate_slug(slug)
    tdir = topic_dir(root, clean_slug)
    seats_path = tdir / "seats.json"
    if not seats_path.exists():
        return {"topicSlug": clean_slug, "collected": [], "differences": [], "collectedAt": datetime.now(timezone.utc).isoformat()}

    seats = json.loads(seats_path.read_text(encoding="utf-8"))
    if not isinstance(seats, dict):
        return {"topicSlug": clean_slug, "collected": [], "differences": [], "collectedAt": datetime.now(timezone.utc).isoformat()}

    try:
        journal = json.loads((tdir / "journal.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        journal = {}
    invocations = journal.get("invocations") if isinstance(journal, dict) else None

    collected: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for seat_id, seat in sorted(seats.items()):
        if not isinstance(seat, dict):
            continue
        thread_ref = seat.get("thread_ref") or seat.get("conversation_id")
        if not isinstance(thread_ref, str) or not thread_ref.strip():
            continue
        provider = str(seat.get("participant") or seat.get("provider") or "").strip().lower()
        def extract(marker: str | None) -> dict[str, Any] | None:
            return extract_latest_assistant_response(
                provider,
                thread_ref,
                marker=marker,
                claude_projects_dir=claude_projects_dir,
                codex_sessions_dir=codex_sessions_dir,
                antigravity_brain_dir=antigravity_brain_dir,
            )

        request = latest_request(invocations, provider)
        request_id, sent = request or (None, False)
        res = extract(request_line(request_id)) if request_id else None
        if res is None and sent:
            pending.append({"seatId": seat_id, "provider": provider, "requestId": request_id})
            continue
        if res is None:
            res, request_id = extract(None), None
        if res is not None:
            collected.append({"seatId": seat_id, "requestId": request_id, **res})

    differences = compute_comparison_notes(collected)
    payload = {
        "topicSlug": clean_slug,
        "collectedAt": datetime.now(timezone.utc).isoformat(),
        "collected": collected,
        "pending": pending,
        "differences": differences,
    }
    out_path = tdir / "scratch" / "collected_opinions.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".locks" / clean_slug / "collected_opinions.lock"
    with FileLock(lock_path):
        atomic_write(out_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return payload
