"""Provenance-First 記憶データベース（SQLite 単一ファイル + FTS5 + Bi-temporal）。

外部 DB クラスタを増やさず、標準ライブラリ `sqlite3` のみで以下を永続化する:
- CoALA 4層 (`working` / `episodic` / `semantic` / `procedural`)
- 人間 (`human`)・AI (`ai`)・システム (`system`) の厳密なアクター分離
- 根拠 URI (`source_uri`) 必須・非破壊の Bi-temporal 履歴 (`valid_from` / `valid_to` / `superseded_by`)
- 決定来歴 (`decisions`: 理由 `rationale` と根拠 URI 必須)
- 対立カード (`conflicts`: 最大3案のプロトタイプ比較ベンチマーク)
- 名指し質問 (`targeted_questions`: blocking 時は自動進行を停止)
- 改善アイデア (`improvement_ideas`: 次トピックへの昇格と `inspired_by` エッジ)
- Sleep-Time 統合 (`consolidate_memory`: トピック横断の `related_topic` エッジ付与と重要度減衰)
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .filelock import FileLock
from .paths import topic_dir, validate_slug

VALID_MEMORY_TIERS = frozenset({"working", "episodic", "semantic", "procedural"})
VALID_ACTOR_TYPES = frozenset({"human", "ai", "system"})
VALID_EVENT_KINDS = frozenset({
    "prompt",
    "opinion",
    "decision",
    "question",
    "answer",
    "conflict",
    "prototype",
    "idea",
    "learning",
    "spec",
})
VALID_DECISION_KINDS = frozenset({
    "unanimous_auto",
    "empirical_win",
    "prototype_win",
    "weighted_chair",
    "chair_override",
    "spec_adopt",
})
VALID_CONFLICT_KINDS = frozenset({"empirical", "design", "preference", "irreversible"})
VALID_CONFLICT_STATUSES = frozenset({"open", "prototyping", "resolved", "escalated_chair"})
VALID_QUESTION_STATUSES = frozenset({"open", "answered", "dismissed"})
VALID_IDEA_STATUSES = frozenset({"open", "promoted", "dismissed"})
MAX_PROTOTYPES_PER_CONFLICT = 3

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]{3,}|[一-龯々ぁ-んァ-ヴー]{2,}")
_STOP_WORDS = frozenset({
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "not", "true", "false",
    "json", "md", "spec", "topic", "round", "これ", "それ", "ため", "こと", "もの", "です", "ます",
    "する", "した", "して", "いる", "ある", "ない", "確認", "対応", "実装", "変更", "修正",
})


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def _memory_dir(root: Path) -> Path:
    return Path(root).resolve() / "minutes" / ".memory"


def memory_db_path(root: Path) -> Path:
    return _memory_dir(root) / "roundtable_memory.sqlite3"


def adopt_decision_id(slug: str, action_id: str) -> str:
    return _stable_id("dec-adopt", validate_slug(slug), action_id)


def _memory_lock_path(root: Path) -> Path:
    lock_dir = Path(root).resolve() / ".locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    return lock_dir / "memory.lock"


def _ensure_finite_float(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{field} must be a finite number")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(num):
        raise ValueError(f"{field} must be finite (NaN/Inf not allowed)")
    return num


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memory_events (
    event_id TEXT PRIMARY KEY,
    topic_slug TEXT NOT NULL,
    round_no INTEGER NOT NULL DEFAULT 1,
    memory_tier TEXT NOT NULL CHECK (memory_tier IN ('working','episodic','semantic','procedural')),
    actor_type TEXT NOT NULL CHECK (actor_type IN ('human','ai','system')),
    actor_id TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT '',
    event_kind TEXT NOT NULL CHECK (event_kind IN ('prompt','opinion','decision','question','answer','conflict','prototype','idea','learning','spec')),
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source_uri TEXT NOT NULL CHECK (length(trim(source_uri)) > 0),
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    ingested_at TEXT NOT NULL,
    superseded_by TEXT,
    salience REAL NOT NULL DEFAULT 0.5,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_memory_events_topic ON memory_events(topic_slug);
CREATE INDEX IF NOT EXISTS idx_memory_events_actor ON memory_events(actor_type, actor_id);
CREATE INDEX IF NOT EXISTS idx_memory_events_valid ON memory_events(valid_to);

CREATE VIRTUAL TABLE IF NOT EXISTS memory_events_fts USING fts5(
    title,
    content,
    topic_slug,
    actor_id,
    event_kind,
    content='memory_events',
    content_rowid='rowid'
);

CREATE TRIGGER IF NOT EXISTS memory_events_ai AFTER INSERT ON memory_events BEGIN
    INSERT INTO memory_events_fts(rowid, title, content, topic_slug, actor_id, event_kind)
    VALUES (new.rowid, new.title, new.content, new.topic_slug, new.actor_id, new.event_kind);
END;

CREATE TRIGGER IF NOT EXISTS memory_events_ad AFTER DELETE ON memory_events BEGIN
    INSERT INTO memory_events_fts(memory_events_fts, rowid, title, content, topic_slug, actor_id, event_kind)
    VALUES ('delete', old.rowid, old.title, old.content, old.topic_slug, old.actor_id, old.event_kind);
END;

CREATE TRIGGER IF NOT EXISTS memory_events_au AFTER UPDATE ON memory_events BEGIN
    INSERT INTO memory_events_fts(memory_events_fts, rowid, title, content, topic_slug, actor_id, event_kind)
    VALUES ('delete', old.rowid, old.title, old.content, old.topic_slug, old.actor_id, old.event_kind);
    INSERT INTO memory_events_fts(rowid, title, content, topic_slug, actor_id, event_kind)
    VALUES (new.rowid, new.title, new.content, new.topic_slug, new.actor_id, new.event_kind);
END;

CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,
    topic_slug TEXT NOT NULL,
    round_no INTEGER NOT NULL DEFAULT 1,
    decision_kind TEXT NOT NULL CHECK (decision_kind IN ('unanimous_auto','empirical_win','prototype_win','weighted_chair','chair_override','spec_adopt')),
    decided_by_type TEXT NOT NULL CHECK (decided_by_type IN ('human','ai','system')),
    decided_by_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    rationale TEXT NOT NULL CHECK (length(trim(rationale)) > 0),
    adopted_from_actors_json TEXT NOT NULL DEFAULT '[]',
    rejected_alternatives_json TEXT NOT NULL DEFAULT '[]',
    evidence_uris_json TEXT NOT NULL DEFAULT '[]',
    reversible INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    valid_to TEXT,
    superseded_by TEXT
);

CREATE INDEX IF NOT EXISTS idx_decisions_topic ON decisions(topic_slug);

CREATE TABLE IF NOT EXISTS conflicts (
    conflict_id TEXT PRIMARY KEY,
    topic_slug TEXT NOT NULL,
    round_no INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    conflict_kind TEXT NOT NULL CHECK (conflict_kind IN ('empirical','design','preference','irreversible')),
    status TEXT NOT NULL CHECK (status IN ('open','prototyping','resolved','escalated_chair')),
    positions_json TEXT NOT NULL DEFAULT '[]',
    prototypes_json TEXT NOT NULL DEFAULT '[]',
    resolution_strategy TEXT NOT NULL DEFAULT '',
    winner_id TEXT,
    resolution_rationale TEXT,
    decision_id TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_conflicts_topic ON conflicts(topic_slug);

CREATE TABLE IF NOT EXISTS targeted_questions (
    question_id TEXT PRIMARY KEY,
    topic_slug TEXT NOT NULL,
    round_no INTEGER NOT NULL DEFAULT 1,
    from_actor_type TEXT NOT NULL CHECK (from_actor_type IN ('human','ai','system')),
    from_actor_id TEXT NOT NULL,
    to_actor_id TEXT NOT NULL,
    question_text TEXT NOT NULL,
    blocking INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('open','answered','dismissed')),
    answer_text TEXT,
    answered_by_type TEXT CHECK (answered_by_type IS NULL OR answered_by_type IN ('human','ai','system')),
    answered_by_id TEXT,
    answer_source_uri TEXT,
    created_at TEXT NOT NULL,
    answered_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_questions_topic_status ON targeted_questions(topic_slug, status);

CREATE TABLE IF NOT EXISTS improvement_ideas (
    idea_id TEXT PRIMARY KEY,
    source_topic_slug TEXT NOT NULL,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('human','ai','system')),
    actor_id TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    impact_score INTEGER NOT NULL DEFAULT 3 CHECK (impact_score BETWEEN 1 AND 5),
    status TEXT NOT NULL CHECK (status IN ('open','promoted','dismissed')),
    promoted_topic_slug TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ideas_topic ON improvement_ideas(source_topic_slug);

CREATE TABLE IF NOT EXISTS memory_edges (
    edge_id TEXT PRIMARY KEY,
    src_event_id TEXT NOT NULL,
    dst_event_id TEXT NOT NULL,
    relation TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 1.0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_edges_src ON memory_edges(src_event_id);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON memory_edges(dst_event_id);
"""


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def _locked_db(root: Path) -> Iterator[sqlite3.Connection]:
    mdir = _memory_dir(root)
    mdir.mkdir(parents=True, exist_ok=True)
    db_path = memory_db_path(root)
    with FileLock(_memory_lock_path(root)):
        conn = _connect(db_path)
        try:
            conn.executescript(_SCHEMA_SQL)
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_memory_db(root: Path) -> Path:
    with _locked_db(root):
        pass
    return memory_db_path(root)


def _add_edge_conn(
    conn: sqlite3.Connection,
    src_event_id: str,
    dst_event_id: str,
    relation: str,
    weight: float = 1.0,
) -> bool:
    edge_id = _stable_id("edge", src_event_id, dst_event_id, relation)
    cur = conn.execute("SELECT 1 FROM memory_edges WHERE edge_id = ?", (edge_id,))
    if cur.fetchone():
        return False
    conn.execute(
        "INSERT INTO memory_edges (edge_id, src_event_id, dst_event_id, relation, weight, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (edge_id, src_event_id, dst_event_id, relation, float(weight), _now_iso()),
    )
    return True


def _validate_actor_type(actor_type: str) -> str:
    val = (actor_type or "").strip().lower()
    if val not in VALID_ACTOR_TYPES:
        raise ValueError(f"invalid actor_type: {actor_type!r} (expected one of {sorted(VALID_ACTOR_TYPES)})")
    return val


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    try:
        meta = json.loads(row["metadata_json"] or "{}")
    except ValueError:
        meta = {}
    return {
        "eventId": row["event_id"],
        "topicSlug": row["topic_slug"],
        "roundNo": int(row["round_no"]),
        "memoryTier": row["memory_tier"],
        "actorType": row["actor_type"],
        "actorId": row["actor_id"],
        "provider": row["provider"],
        "eventKind": row["event_kind"],
        "title": row["title"],
        "content": row["content"],
        "sourceUri": row["source_uri"],
        "validFrom": row["valid_from"],
        "validTo": row["valid_to"],
        "ingestedAt": row["ingested_at"],
        "supersededBy": row["superseded_by"],
        "salience": float(row["salience"]),
        "metadata": meta,
    }


def _row_to_decision(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "decisionId": row["decision_id"],
        "topicSlug": row["topic_slug"],
        "roundNo": int(row["round_no"]),
        "decisionKind": row["decision_kind"],
        "decidedByType": row["decided_by_type"],
        "decidedById": row["decided_by_id"],
        "summary": row["summary"],
        "rationale": row["rationale"],
        "adoptedFromActors": json.loads(row["adopted_from_actors_json"] or "[]"),
        "rejectedAlternatives": json.loads(row["rejected_alternatives_json"] or "[]"),
        "evidenceUris": json.loads(row["evidence_uris_json"] or "[]"),
        "reversible": bool(row["reversible"]),
        "createdAt": row["created_at"],
        "validTo": row["valid_to"],
        "supersededBy": row["superseded_by"],
    }


def _row_to_conflict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "conflictId": row["conflict_id"],
        "topicSlug": row["topic_slug"],
        "roundNo": int(row["round_no"]),
        "title": row["title"],
        "conflictKind": row["conflict_kind"],
        "status": row["status"],
        "positions": json.loads(row["positions_json"] or "[]"),
        "prototypes": json.loads(row["prototypes_json"] or "[]"),
        "resolutionStrategy": row["resolution_strategy"],
        "winnerId": row["winner_id"],
        "resolutionRationale": row["resolution_rationale"],
        "decisionId": row["decision_id"],
        "createdAt": row["created_at"],
        "resolvedAt": row["resolved_at"],
    }


def _row_to_question(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "questionId": row["question_id"],
        "topicSlug": row["topic_slug"],
        "roundNo": int(row["round_no"]),
        "fromActorType": row["from_actor_type"],
        "fromActorId": row["from_actor_id"],
        "toActorId": row["to_actor_id"],
        "questionText": row["question_text"],
        "blocking": bool(row["blocking"]),
        "status": row["status"],
        "answerText": row["answer_text"],
        "answeredByType": row["answered_by_type"],
        "answeredById": row["answered_by_id"],
        "answerSourceUri": row["answer_source_uri"],
        "createdAt": row["created_at"],
        "answeredAt": row["answered_at"],
    }


def _row_to_idea(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "ideaId": row["idea_id"],
        "sourceTopicSlug": row["source_topic_slug"],
        "actorType": row["actor_type"],
        "actorId": row["actor_id"],
        "provider": row["provider"],
        "title": row["title"],
        "detail": row["detail"],
        "impactScore": int(row["impact_score"]),
        "status": row["status"],
        "promotedTopicSlug": row["promoted_topic_slug"],
        "createdAt": row["created_at"],
    }


def _upsert_event_conn(
    conn: sqlite3.Connection,
    *,
    topic_slug: str,
    event_kind: str,
    actor_type: str,
    actor_id: str,
    title: str,
    content: str,
    source_uri: str,
    round_no: int = 1,
    memory_tier: str = "episodic",
    provider: str = "",
    salience: float = 0.5,
    valid_from: str | None = None,
    event_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clean_slug = validate_slug(topic_slug)
    clean_actor_type = _validate_actor_type(actor_type)
    clean_tier = (memory_tier or "episodic").strip().lower()
    if clean_tier not in VALID_MEMORY_TIERS:
        raise ValueError(f"invalid memory_tier: {memory_tier!r}")
    clean_kind = (event_kind or "").strip().lower()
    if clean_kind not in VALID_EVENT_KINDS:
        raise ValueError(f"invalid event_kind: {event_kind!r}")
    clean_uri = (source_uri or "").strip()
    if not clean_uri:
        raise ValueError("source_uri must not be empty")
    clean_actor_id = (actor_id or "").strip() or "unknown"
    now = _now_iso()
    eid = (event_id or "").strip() or f"evt-{uuid.uuid4().hex[:12]}"
    vf = valid_from or now
    meta_json = json.dumps(metadata or {}, ensure_ascii=False)
    sal = max(0.0, min(1.0, float(salience)))

    existing = conn.execute("SELECT valid_to, superseded_by FROM memory_events WHERE event_id = ?", (eid,)).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE memory_events
               SET topic_slug = ?, round_no = ?, memory_tier = ?, actor_type = ?, actor_id = ?,
                   provider = ?, event_kind = ?, title = ?, content = ?, source_uri = ?,
                   salience = ?, metadata_json = ?
             WHERE event_id = ?
            """,
            (
                clean_slug,
                int(round_no),
                clean_tier,
                clean_actor_type,
                clean_actor_id,
                (provider or "").strip().lower(),
                clean_kind,
                title.strip() or clean_kind,
                content,
                clean_uri,
                sal,
                meta_json,
                eid,
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO memory_events (
                event_id, topic_slug, round_no, memory_tier, actor_type, actor_id,
                provider, event_kind, title, content, source_uri, valid_from,
                valid_to, ingested_at, superseded_by, salience, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?)
            """,
            (
                eid,
                clean_slug,
                int(round_no),
                clean_tier,
                clean_actor_type,
                clean_actor_id,
                (provider or "").strip().lower(),
                clean_kind,
                title.strip() or clean_kind,
                content,
                clean_uri,
                vf,
                now,
                sal,
                meta_json,
            ),
        )
    row = conn.execute("SELECT * FROM memory_events WHERE event_id = ?", (eid,)).fetchone()
    return _row_to_event(row)


def upsert_memory_event(
    root: Path,
    *,
    topic_slug: str,
    event_kind: str,
    actor_type: str,
    actor_id: str,
    title: str,
    content: str,
    source_uri: str,
    round_no: int = 1,
    memory_tier: str = "episodic",
    provider: str = "",
    salience: float = 0.5,
    valid_from: str | None = None,
    event_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with _locked_db(root) as conn:
        return _upsert_event_conn(
            conn,
            topic_slug=topic_slug,
            event_kind=event_kind,
            actor_type=actor_type,
            actor_id=actor_id,
            title=title,
            content=content,
            source_uri=source_uri,
            round_no=round_no,
            memory_tier=memory_tier,
            provider=provider,
            salience=salience,
            valid_from=valid_from,
            event_id=event_id,
            metadata=metadata,
        )


def supersede_event(
    root: Path,
    old_event_id: str,
    *,
    topic_slug: str,
    event_kind: str,
    actor_type: str,
    actor_id: str,
    title: str,
    content: str,
    source_uri: str,
    round_no: int = 1,
    memory_tier: str = "semantic",
    provider: str = "",
    salience: float = 0.7,
    new_event_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """既存イベントを削除せず valid_to と superseded_by を設定し、新イベントへ置換リンクを張る。"""
    with _locked_db(root) as conn:
        old = conn.execute("SELECT event_id, valid_to FROM memory_events WHERE event_id = ?", (old_event_id,)).fetchone()
        if not old:
            raise ValueError(f"unknown event_id: {old_event_id}")
        if old["valid_to"] is not None:
            raise ValueError(f"event already superseded: {old_event_id}")
        if new_event_id is not None and new_event_id.strip() == old_event_id:
            raise ValueError("new_event_id must differ from old_event_id")
        now = _now_iso()
        new_evt = _upsert_event_conn(
            conn,
            topic_slug=topic_slug,
            event_kind=event_kind,
            actor_type=actor_type,
            actor_id=actor_id,
            title=title,
            content=content,
            source_uri=source_uri,
            round_no=round_no,
            memory_tier=memory_tier,
            provider=provider,
            salience=salience,
            valid_from=now,
            event_id=new_event_id,
            metadata=metadata,
        )
        conn.execute(
            "UPDATE memory_events SET valid_to = ?, superseded_by = ? WHERE event_id = ?",
            (now, new_evt["eventId"], old_event_id),
        )
        _add_edge_conn(conn, new_evt["eventId"], old_event_id, "supersedes", weight=1.0)
        return new_evt


def record_decision(
    root: Path,
    *,
    topic_slug: str,
    decision_kind: str,
    decided_by_type: str,
    decided_by_id: str,
    summary: str,
    rationale: str,
    evidence_uris: list[str],
    adopted_from_actors: list[str] | None = None,
    rejected_alternatives: list[str] | None = None,
    reversible: bool = True,
    round_no: int = 1,
    decision_id: str | None = None,
) -> dict[str, Any]:
    """決定来歴を保存する。空の rationale と根拠 URI ゼロ件は拒否する。"""
    clean_slug = validate_slug(topic_slug)
    clean_kind = (decision_kind or "").strip().lower()
    if clean_kind not in VALID_DECISION_KINDS:
        raise ValueError(f"invalid decision_kind: {decision_kind!r}")
    clean_by_type = _validate_actor_type(decided_by_type)
    clean_summary = (summary or "").strip()
    if not clean_summary:
        raise ValueError("decision summary must not be empty")
    clean_rationale = (rationale or "").strip()
    if not clean_rationale:
        raise ValueError("decision rationale must not be empty")
    clean_uris = [str(u).strip() for u in (evidence_uris or []) if str(u).strip()]
    if not clean_uris:
        raise ValueError("decision requires at least one evidence_uri")
    clean_adopted = [str(a).strip() for a in (adopted_from_actors or []) if str(a).strip()]
    clean_rejected = [str(r).strip() for r in (rejected_alternatives or []) if str(r).strip()]
    did = (decision_id or "").strip() or f"dec-{uuid.uuid4().hex[:12]}"
    now = _now_iso()

    with _locked_db(root) as conn:
        conn.execute(
            """
            INSERT INTO decisions (
                decision_id, topic_slug, round_no, decision_kind, decided_by_type,
                decided_by_id, summary, rationale, adopted_from_actors_json,
                rejected_alternatives_json, evidence_uris_json, reversible,
                created_at, valid_to, superseded_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
            ON CONFLICT(decision_id) DO UPDATE SET
                summary = excluded.summary,
                rationale = excluded.rationale,
                adopted_from_actors_json = excluded.adopted_from_actors_json,
                rejected_alternatives_json = excluded.rejected_alternatives_json,
                evidence_uris_json = excluded.evidence_uris_json,
                reversible = excluded.reversible
            """,
            (
                did,
                clean_slug,
                int(round_no),
                clean_kind,
                clean_by_type,
                (decided_by_id or "").strip() or "unknown",
                clean_summary,
                clean_rationale,
                json.dumps(clean_adopted, ensure_ascii=False),
                json.dumps(clean_rejected, ensure_ascii=False),
                json.dumps(clean_uris, ensure_ascii=False),
                1 if reversible else 0,
                now,
            ),
        )
        evt = _upsert_event_conn(
            conn,
            topic_slug=clean_slug,
            event_kind="decision",
            actor_type=clean_by_type,
            actor_id=(decided_by_id or "").strip() or "unknown",
            title=f"[{clean_kind}] {clean_summary}",
            content=f"{clean_rationale}\n根拠: {', '.join(clean_uris)}",
            source_uri=clean_uris[0],
            round_no=round_no,
            memory_tier="semantic",
            salience=0.95,
            event_id=f"evt-{did}",
            metadata={
                "decisionId": did,
                "decisionKind": clean_kind,
                "adoptedFromActors": clean_adopted,
                "rejectedAlternatives": clean_rejected,
                "reversible": bool(reversible),
            },
        )
        for actor in clean_adopted:
            rows = conn.execute(
                "SELECT event_id FROM memory_events WHERE topic_slug = ? AND (actor_id = ? OR provider = ?) ORDER BY ingested_at DESC LIMIT 1",
                (clean_slug, actor, actor.lower()),
            ).fetchall()
            for r in rows:
                _add_edge_conn(conn, evt["eventId"], r["event_id"], "adopted_from", weight=1.0)
        row = conn.execute("SELECT * FROM decisions WHERE decision_id = ?", (did,)).fetchone()
        return _row_to_decision(row)


def open_conflict(
    root: Path,
    *,
    topic_slug: str,
    title: str,
    conflict_kind: str,
    positions: list[dict[str, Any]],
    round_no: int = 1,
    conflict_id: str | None = None,
) -> dict[str, Any]:
    clean_slug = validate_slug(topic_slug)
    clean_kind = (conflict_kind or "").strip().lower()
    if clean_kind not in VALID_CONFLICT_KINDS:
        raise ValueError(f"invalid conflict_kind: {conflict_kind!r}")
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("conflict title must not be empty")
    status = "escalated_chair" if clean_kind in {"preference", "irreversible"} else "open"
    cid = (conflict_id or "").strip() or f"conf-{uuid.uuid4().hex[:10]}"
    now = _now_iso()

    with _locked_db(root) as conn:
        conn.execute(
            """
            INSERT INTO conflicts (
                conflict_id, topic_slug, round_no, title, conflict_kind, status,
                positions_json, prototypes_json, resolution_strategy, winner_id,
                resolution_rationale, decision_id, created_at, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, '[]', '', NULL, NULL, NULL, ?, NULL)
            """,
            (cid, clean_slug, int(round_no), clean_title, clean_kind, status, json.dumps(positions or [], ensure_ascii=False), now),
        )
        _upsert_event_conn(
            conn,
            topic_slug=clean_slug,
            event_kind="conflict",
            actor_type="system",
            actor_id="consensus",
            title=f"対立: {clean_title}",
            content=json.dumps(positions or [], ensure_ascii=False),
            source_uri=f"conflict://{clean_slug}/{cid}",
            round_no=round_no,
            memory_tier="working",
            salience=0.85,
            event_id=f"evt-{cid}",
        )
        row = conn.execute("SELECT * FROM conflicts WHERE conflict_id = ?", (cid,)).fetchone()
        return _row_to_conflict(row)


def add_prototype_benchmark(
    root: Path,
    conflict_id: str,
    *,
    proto_id: str,
    label: str,
    owner: str,
    passed: bool,
    score: float,
    latency_ms: float | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """対立カードに試作ベンチマークを登録する（最大3案、同一 proto_id は置換）。"""
    pid = (proto_id or "").strip()
    if not pid:
        raise ValueError("proto_id must not be empty")
    clean_score = _ensure_finite_float(score, "score")
    clean_latency = _ensure_finite_float(latency_ms, "latency_ms") if latency_ms is not None else None
    with _locked_db(root) as conn:
        row = conn.execute("SELECT * FROM conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
        if not row:
            raise ValueError(f"unknown conflict_id: {conflict_id}")
        if row["status"] == "resolved":
            raise ValueError(f"conflict already resolved: {conflict_id}")
        protos = json.loads(row["prototypes_json"] or "[]")
        entry = {
            "id": pid,
            "label": (label or pid).strip(),
            "owner": (owner or "unknown").strip(),
            "passed": bool(passed),
            "score": clean_score,
            "latencyMs": clean_latency,
            "notes": (notes or "").strip(),
            "recordedAt": _now_iso(),
        }
        updated = [p for p in protos if str(p.get("id")) != pid]
        if len(updated) >= MAX_PROTOTYPES_PER_CONFLICT:
            raise ValueError(f"prototype limit exceeded (max {MAX_PROTOTYPES_PER_CONFLICT} per conflict)")
        updated.append(entry)
        conn.execute(
            "UPDATE conflicts SET prototypes_json = ?, status = CASE WHEN status = 'resolved' THEN status ELSE 'prototyping' END WHERE conflict_id = ?",
            (json.dumps(updated, ensure_ascii=False), conflict_id),
        )
        _upsert_event_conn(
            conn,
            topic_slug=row["topic_slug"],
            event_kind="prototype",
            actor_type="ai",
            actor_id=entry["owner"],
            provider=entry["owner"].lower(),
            title=f"試作[{entry['label']}] score={entry['score']} pass={entry['passed']}",
            content=entry["notes"] or entry["label"],
            source_uri=f"prototype://{row['topic_slug']}/{conflict_id}/{pid}",
            round_no=int(row["round_no"]),
            memory_tier="episodic",
            salience=0.8,
            event_id=_stable_id("evt-proto", conflict_id, pid),
        )
        refreshed = conn.execute("SELECT * FROM conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
        return _row_to_conflict(refreshed)


def resolve_conflict(
    root: Path,
    conflict_id: str,
    *,
    strategy: str,
    winner_id: str,
    rationale: str,
    decided_by_type: str,
    decided_by_id: str,
    evidence_uris: list[str] | None = None,
    adopted_from_actors: list[str] | None = None,
) -> dict[str, Any]:
    clean_rationale = (rationale or "").strip()
    if not clean_rationale:
        raise ValueError("conflict resolution rationale must not be empty")
    strategy_map = {
        "empirical_win": "empirical_win",
        "prototype_win": "prototype_win",
        "weighted_chair": "weighted_chair",
        "chair_override": "chair_override",
        "unanimous_auto": "unanimous_auto",
    }
    strat_key = (strategy or "").strip().lower()
    if strat_key not in strategy_map:
        raise ValueError(f"invalid resolution strategy: {strategy!r}")
    decision_kind = strategy_map[strat_key]

    with _locked_db(root) as conn:
        row = conn.execute("SELECT * FROM conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
        if not row:
            raise ValueError(f"unknown conflict_id: {conflict_id}")
        if row["status"] == "resolved":
            raise ValueError(f"conflict already resolved: {conflict_id}")
        slug = row["topic_slug"]
        uris = [str(u).strip() for u in (evidence_uris or []) if str(u).strip()]
        if not uris:
            uris = [f"conflict://{slug}/{conflict_id}"]
        clean_by_type = _validate_actor_type(decided_by_type)
        now = _now_iso()
        did = f"dec-{uuid.uuid4().hex[:12]}"
        summary = f"対立解決: {row['title']} -> {winner_id}"
        conn.execute(
            """
            INSERT INTO decisions (
                decision_id, topic_slug, round_no, decision_kind, decided_by_type,
                decided_by_id, summary, rationale, adopted_from_actors_json,
                rejected_alternatives_json, evidence_uris_json, reversible,
                created_at, valid_to, superseded_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, NULL, NULL)
            """,
            (
                did,
                slug,
                int(row["round_no"]),
                decision_kind,
                clean_by_type,
                (decided_by_id or "").strip() or "unknown",
                summary,
                clean_rationale,
                json.dumps(adopted_from_actors or ([winner_id] if winner_id else []), ensure_ascii=False),
                json.dumps(uris, ensure_ascii=False),
                0 if row["conflict_kind"] == "irreversible" else 1,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE conflicts
               SET status = 'resolved', resolution_strategy = ?, winner_id = ?,
                   resolution_rationale = ?, decision_id = ?, resolved_at = ?
             WHERE conflict_id = ?
            """,
            (decision_kind, (winner_id or "").strip(), clean_rationale, did, now, conflict_id),
        )
        dec_evt = _upsert_event_conn(
            conn,
            topic_slug=slug,
            event_kind="decision",
            actor_type=clean_by_type,
            actor_id=(decided_by_id or "").strip() or "unknown",
            title=f"[{decision_kind}] {summary}",
            content=clean_rationale,
            source_uri=uris[0],
            round_no=int(row["round_no"]),
            memory_tier="semantic",
            salience=0.95,
            event_id=f"evt-{did}",
        )
        _add_edge_conn(conn, dec_evt["eventId"], f"evt-{conflict_id}", "resolves", weight=1.0)
        refreshed = conn.execute("SELECT * FROM conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
        dec_row = conn.execute("SELECT * FROM decisions WHERE decision_id = ?", (did,)).fetchone()
        return {"conflict": _row_to_conflict(refreshed), "decision": _row_to_decision(dec_row)}


def ask_targeted_question(
    root: Path,
    *,
    topic_slug: str,
    from_actor_type: str,
    from_actor_id: str,
    to_actor_id: str,
    question_text: str,
    blocking: bool = False,
    round_no: int = 1,
    question_id: str | None = None,
) -> dict[str, Any]:
    clean_slug = validate_slug(topic_slug)
    clean_from_type = _validate_actor_type(from_actor_type)
    clean_q = (question_text or "").strip()
    if not clean_q:
        raise ValueError("question_text must not be empty")
    clean_to = (to_actor_id or "").strip().lower()
    if not clean_to:
        raise ValueError("to_actor_id must not be empty")
    qid = (question_id or "").strip() or _stable_id("q", clean_slug, clean_to, clean_q)
    now = _now_iso()

    with _locked_db(root) as conn:
        existing = conn.execute("SELECT * FROM targeted_questions WHERE question_id = ?", (qid,)).fetchone()
        if existing:
            return _row_to_question(existing)
        conn.execute(
            """
            INSERT INTO targeted_questions (
                question_id, topic_slug, round_no, from_actor_type, from_actor_id,
                to_actor_id, question_text, blocking, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (
                qid,
                clean_slug,
                int(round_no),
                clean_from_type,
                (from_actor_id or "").strip() or "unknown",
                clean_to,
                clean_q,
                1 if blocking else 0,
                now,
            ),
        )
        _upsert_event_conn(
            conn,
            topic_slug=clean_slug,
            event_kind="question",
            actor_type=clean_from_type,
            actor_id=(from_actor_id or "").strip() or "unknown",
            title=f"質問 @{clean_to}" + (" [BLOCKING]" if blocking else ""),
            content=clean_q,
            source_uri=f"question://{clean_slug}/{qid}",
            round_no=round_no,
            memory_tier="working",
            salience=0.9 if blocking else 0.7,
            event_id=f"evt-{qid}",
        )
        row = conn.execute("SELECT * FROM targeted_questions WHERE question_id = ?", (qid,)).fetchone()
        return _row_to_question(row)


def answer_targeted_question(
    root: Path,
    question_id: str,
    *,
    answer_text: str,
    answered_by_type: str,
    answered_by_id: str,
    source_uri: str | None = None,
) -> dict[str, Any]:
    clean_ans = (answer_text or "").strip()
    if not clean_ans:
        raise ValueError("answer_text must not be empty")
    clean_type = _validate_actor_type(answered_by_type)
    now = _now_iso()

    with _locked_db(root) as conn:
        row = conn.execute("SELECT * FROM targeted_questions WHERE question_id = ?", (question_id,)).fetchone()
        if not row:
            raise ValueError(f"unknown question_id: {question_id}")
        uri = (source_uri or "").strip() or f"answer://{row['topic_slug']}/{question_id}"
        conn.execute(
            """
            UPDATE targeted_questions
               SET status = 'answered', answer_text = ?, answered_by_type = ?,
                   answered_by_id = ?, answer_source_uri = ?, answered_at = ?
             WHERE question_id = ?
            """,
            (clean_ans, clean_type, (answered_by_id or "").strip() or "unknown", uri, now, question_id),
        )
        ans_evt = _upsert_event_conn(
            conn,
            topic_slug=row["topic_slug"],
            event_kind="answer",
            actor_type=clean_type,
            actor_id=(answered_by_id or "").strip() or "unknown",
            provider=(answered_by_id or "").strip().lower() if clean_type == "ai" else "",
            title=f"回答 @{row['to_actor_id']}",
            content=clean_ans,
            source_uri=uri,
            round_no=int(row["round_no"]),
            memory_tier="episodic",
            salience=0.8,
            event_id=f"evt-ans-{question_id}",
        )
        _add_edge_conn(conn, ans_evt["eventId"], f"evt-{question_id}", "answers", weight=1.0)
        refreshed = conn.execute("SELECT * FROM targeted_questions WHERE question_id = ?", (question_id,)).fetchone()
        return _row_to_question(refreshed)


def list_targeted_questions(
    root: Path,
    *,
    topic_slug: str | None = None,
    status: str | None = None,
    to_actor_id: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if topic_slug:
        clauses.append("topic_slug = ?")
        params.append(validate_slug(topic_slug))
    if status:
        clauses.append("status = ?")
        params.append(status.strip().lower())
    if to_actor_id:
        clauses.append("lower(to_actor_id) = ?")
        params.append(to_actor_id.strip().lower())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _locked_db(root) as conn:
        rows = conn.execute(
            f"SELECT * FROM targeted_questions {where} ORDER BY blocking DESC, created_at DESC",
            params,
        ).fetchall()
        return [_row_to_question(r) for r in rows]


def record_improvement_idea(
    root: Path,
    *,
    source_topic_slug: str,
    actor_type: str,
    actor_id: str,
    title: str,
    detail: str,
    provider: str = "",
    impact_score: int = 3,
    idea_id: str | None = None,
) -> dict[str, Any]:
    clean_slug = validate_slug(source_topic_slug)
    clean_actor_type = _validate_actor_type(actor_type)
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("idea title must not be empty")
    clean_detail = (detail or clean_title).strip()
    score = max(1, min(5, int(impact_score)))
    iid = (idea_id or "").strip() or _stable_id("idea", clean_slug, clean_title)
    now = _now_iso()

    with _locked_db(root) as conn:
        existing = conn.execute("SELECT * FROM improvement_ideas WHERE idea_id = ?", (iid,)).fetchone()
        if existing:
            return _row_to_idea(existing)
        conn.execute(
            """
            INSERT INTO improvement_ideas (
                idea_id, source_topic_slug, actor_type, actor_id, provider,
                title, detail, impact_score, status, promoted_topic_slug, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', NULL, ?)
            """,
            (
                iid,
                clean_slug,
                clean_actor_type,
                (actor_id or "").strip() or "unknown",
                (provider or "").strip().lower(),
                clean_title,
                clean_detail,
                score,
                now,
            ),
        )
        _upsert_event_conn(
            conn,
            topic_slug=clean_slug,
            event_kind="idea",
            actor_type=clean_actor_type,
            actor_id=(actor_id or "").strip() or "unknown",
            provider=(provider or "").strip().lower(),
            title=f"改善案: {clean_title}",
            content=clean_detail,
            source_uri=f"idea://{clean_slug}/{iid}",
            memory_tier="semantic",
            salience=min(1.0, 0.4 + 0.1 * score),
            event_id=f"evt-{iid}",
        )
        row = conn.execute("SELECT * FROM improvement_ideas WHERE idea_id = ?", (iid,)).fetchone()
        return _row_to_idea(row)


def get_idea(root: Path, idea_id: str) -> dict[str, Any]:
    clean_id = (idea_id or "").strip()
    if not clean_id:
        raise ValueError("idea_id must not be empty")
    with _locked_db(root) as conn:
        row = conn.execute("SELECT * FROM improvement_ideas WHERE idea_id = ?", (clean_id,)).fetchone()
        if not row:
            raise ValueError(f"unknown idea_id: {clean_id}")
        return _row_to_idea(row)


def promote_idea(root: Path, idea_id: str, promoted_topic_slug: str) -> dict[str, Any]:
    clean_target = validate_slug(promoted_topic_slug)
    with _locked_db(root) as conn:
        row = conn.execute("SELECT * FROM improvement_ideas WHERE idea_id = ?", (idea_id,)).fetchone()
        if not row:
            raise ValueError(f"unknown idea_id: {idea_id}")
        if row["status"] != "open":
            raise ValueError(f"idea is not open for promotion: {idea_id} (status={row['status']})")
        conn.execute(
            "UPDATE improvement_ideas SET status = 'promoted', promoted_topic_slug = ? WHERE idea_id = ?",
            (clean_target, idea_id),
        )
        new_evt = _upsert_event_conn(
            conn,
            topic_slug=clean_target,
            event_kind="prompt",
            actor_type="human",
            actor_id="chair",
            title=f"昇格議題: {row['title']}",
            content=row["detail"],
            source_uri=f"idea://{row['source_topic_slug']}/{idea_id}",
            memory_tier="episodic",
            salience=0.85,
            event_id=_stable_id("evt-promoted", idea_id, clean_target),
        )
        _add_edge_conn(conn, new_evt["eventId"], f"evt-{idea_id}", "inspired_by", weight=1.0)
        refreshed = conn.execute("SELECT * FROM improvement_ideas WHERE idea_id = ?", (idea_id,)).fetchone()
        return _row_to_idea(refreshed)


def sync_topic_to_memory(root: Path, slug: str) -> dict[str, int]:
    """外部 Git 正本（journal / collected_opinions / specs / learning_notes）を記憶 DB へ冪等に同期する。"""
    clean_slug = validate_slug(slug)
    tdir = topic_dir(root, clean_slug)
    journal_path = tdir / "journal.json"
    if not journal_path.exists():
        return {"events": 0, "decisions": 0}
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"events": 0, "decisions": 0}
    if not isinstance(journal, dict):
        return {"events": 0, "decisions": 0}

    ev_count = 0
    dec_count = 0
    with _locked_db(root) as conn:
        for idx, action in enumerate(journal.get("human_actions") or []):
            if not isinstance(action, dict):
                continue
            aid = str(action.get("id") or f"idx-{idx}")
            act_name = str(action.get("action") or "note")
            at = str(action.get("at") or _now_iso())
            is_system = act_name in {"workspace.relay_round"} and action.get("auto") is True
            actor_type = "system" if is_system else "human"
            actor_id = "system" if is_system else "chair"
            if act_name == "workspace.adopt":
                ver = str(action.get("spec_version") or "v?")
                reason = str(action.get("reason") or "採用記録").strip() or "採用記録"
                text = str(action.get("text") or "").strip()
                uri = f"topic://{clean_slug}/specs/spec_{ver}.md"
                did = _stable_id("dec-adopt", clean_slug, aid)
                dec_by_type = str(action.get("decided_by_type") or "human").strip().lower()
                if dec_by_type not in VALID_ACTOR_TYPES:
                    dec_by_type = "human"
                dec_by_id = str(action.get("decided_by_id") or ("consensus" if dec_by_type == "system" else "chair")).strip() or "chair"
                dec_kind = str(action.get("decision_kind") or ("unanimous_auto" if dec_by_type == "system" else "spec_adopt")).strip().lower()
                if dec_kind not in VALID_DECISION_KINDS:
                    dec_kind = "spec_adopt"
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO decisions (
                        decision_id, topic_slug, round_no, decision_kind, decided_by_type,
                        decided_by_id, summary, rationale, adopted_from_actors_json,
                        rejected_alternatives_json, evidence_uris_json, reversible,
                        created_at, valid_to, superseded_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, NULL, NULL)
                    """,
                    (
                        did,
                        clean_slug,
                        int(journal.get("round") or 1),
                        dec_kind,
                        dec_by_type,
                        dec_by_id,
                        f"Spec {ver} 採用",
                        reason,
                        json.dumps(action.get("response_ids") or [], ensure_ascii=False),
                        json.dumps(action.get("rejected_alternatives") or [], ensure_ascii=False),
                        json.dumps([uri], ensure_ascii=False),
                        at,
                    ),
                )
                if cur.rowcount > 0:
                    dec_count += 1
                _upsert_event_conn(
                    conn,
                    topic_slug=clean_slug,
                    event_kind="spec",
                    actor_type=dec_by_type,
                    actor_id=dec_by_id,
                    title=f"Spec {ver} 採用",
                    content=(text or reason)[:4000],
                    source_uri=uri,
                    round_no=int(journal.get("round") or 1),
                    memory_tier="semantic",
                    salience=0.95,
                    valid_from=at,
                    event_id=_stable_id("evt-adopt", clean_slug, aid),
                )
                ev_count += 1
            elif act_name == "workspace.learn":
                cid = str(action.get("card_id") or aid)
                title = str(action.get("title") or cid)
                memo = str(action.get("memo") or action.get("status") or "")
                _upsert_event_conn(
                    conn,
                    topic_slug=clean_slug,
                    event_kind="learning",
                    actor_type="human",
                    actor_id="chair",
                    title=f"学習: {title}",
                    content=memo[:4000],
                    source_uri=f"topic://{clean_slug}/learning_notes.md#{cid}",
                    round_no=int(journal.get("round") or 1),
                    memory_tier="procedural",
                    salience=0.75,
                    valid_from=at,
                    event_id=_stable_id("evt-learn", clean_slug, aid),
                )
                ev_count += 1
            else:
                _upsert_event_conn(
                    conn,
                    topic_slug=clean_slug,
                    event_kind="prompt",
                    actor_type=actor_type,
                    actor_id=actor_id,
                    title=f"{act_name}",
                    content=str(action.get("focus_prompt") or json.dumps(action, ensure_ascii=False))[:2000],
                    source_uri=f"topic://{clean_slug}/journal.json#{aid}",
                    round_no=int(action.get("round") or journal.get("round") or 1),
                    memory_tier="episodic",
                    salience=0.55,
                    valid_from=at,
                    event_id=_stable_id("evt-act", clean_slug, aid),
                )
                ev_count += 1

        collected_path = tdir / "scratch" / "collected_opinions.json"
        if collected_path.exists():
            try:
                cdata = json.loads(collected_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                cdata = {}
            for item in (cdata.get("collected") or []):
                if not isinstance(item, dict):
                    continue
                sid = str(item.get("seatId") or item.get("provider") or "seat")
                prov = str(item.get("provider") or sid).strip().lower()
                summary = str(item.get("summary") or item.get("excerpt") or "").strip()
                if not summary:
                    continue
                ref = str(item.get("threadRef") or item.get("sourcePath") or f"topic://{clean_slug}/scratch/collected_opinions.json#{sid}")
                _upsert_event_conn(
                    conn,
                    topic_slug=clean_slug,
                    event_kind="opinion",
                    actor_type="ai",
                    actor_id=sid,
                    provider=prov,
                    title=f"{prov} 意見 ({sid})",
                    content=summary[:4000],
                    source_uri=ref,
                    round_no=int(journal.get("round") or 1),
                    memory_tier="episodic",
                    salience=0.75,
                    event_id=_stable_id("evt-op", clean_slug, sid, summary[:120]),
                    metadata={"stance": str(item.get("stance") or "")},
                )
                ev_count += 1
    return {"events": ev_count, "decisions": dec_count}


def _safe_fts_query(raw: str) -> str:
    tokens = [t for t in _TOKEN_RE.findall(raw or "") if len(t) >= 2]
    if not tokens:
        return ""
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens[:8])


def search_memory(
    root: Path,
    query: str,
    *,
    topic_slug: str | None = None,
    actor_type: str | None = None,
    include_superseded: bool = False,
    limit: int = 30,
) -> dict[str, Any]:
    """FTS5 と日本語 CJK 部分一致 LIKE を併用して記憶を横断検索し、1ホップ関連エッジも返す。"""
    q = (query or "").strip()
    lim = max(1, min(100, int(limit)))
    filters: list[str] = []
    params: list[Any] = []
    if topic_slug:
        filters.append("e.topic_slug = ?")
        params.append(validate_slug(topic_slug))
    if actor_type:
        filters.append("e.actor_type = ?")
        params.append(_validate_actor_type(actor_type))
    if not include_superseded:
        filters.append("e.valid_to IS NULL")

    found_rows: dict[str, sqlite3.Row] = {}
    with _locked_db(root) as conn:
        if not q:
            where = f"WHERE {' AND '.join(filters)}" if filters else ""
            for row in conn.execute(
                f"SELECT e.* FROM memory_events e {where} ORDER BY e.salience DESC, e.ingested_at DESC LIMIT ?",
                [*params, lim],
            ).fetchall():
                found_rows[row["event_id"]] = row
        else:
            fts_q = _safe_fts_query(q)
            if fts_q:
                try:
                    fts_where = ["memory_events_fts MATCH ?", *filters]
                    sql = (
                        f"SELECT e.* FROM memory_events_fts "
                        f"JOIN memory_events e ON e.rowid = memory_events_fts.rowid "
                        f"WHERE {' AND '.join(fts_where)} "
                        f"ORDER BY bm25(memory_events_fts), e.salience DESC LIMIT ?"
                    )
                    for row in conn.execute(sql, [fts_q, *params, lim]).fetchall():
                        found_rows[row["event_id"]] = row
                except sqlite3.OperationalError:
                    pass
            # 日本語部分一致フォールバック・統合（ワイルドカード文字をエスケープ）
            like_pat = f"%{_escape_like(q)}%"
            like_where = [
                "(e.title LIKE ? ESCAPE '\\' OR e.content LIKE ? ESCAPE '\\' OR e.actor_id LIKE ? ESCAPE '\\' OR e.source_uri LIKE ? ESCAPE '\\')",
                *filters,
            ]
            for row in conn.execute(
                f"SELECT e.* FROM memory_events e WHERE {' AND '.join(like_where)} ORDER BY e.salience DESC, e.ingested_at DESC LIMIT ?",
                [like_pat, like_pat, like_pat, like_pat, *params, lim],
            ).fetchall():
                found_rows.setdefault(row["event_id"], row)

        items = [_row_to_event(r) for r in list(found_rows.values())[:lim]]
        eids = [item["eventId"] for item in items]
        edges: list[dict[str, Any]] = []
        if eids:
            placeholders = ",".join("?" for _ in eids)
            for er in conn.execute(
                f"SELECT * FROM memory_edges WHERE src_event_id IN ({placeholders}) OR dst_event_id IN ({placeholders}) LIMIT 100",
                [*eids, *eids],
            ).fetchall():
                edges.append({
                    "edgeId": er["edge_id"],
                    "srcEventId": er["src_event_id"],
                    "dstEventId": er["dst_event_id"],
                    "relation": er["relation"],
                    "weight": float(er["weight"]),
                })
        counts = {"human": 0, "ai": 0, "system": 0}
        for item in items:
            at = item["actorType"]
            if at in counts:
                counts[at] += 1
        return {"items": items, "relatedEdges": edges, "counts": counts}


def get_topic_memory_bundle(root: Path, slug: str) -> dict[str, Any]:
    clean_slug = validate_slug(slug)
    with _locked_db(root) as conn:
        events = [
            _row_to_event(r)
            for r in conn.execute(
                "SELECT * FROM memory_events WHERE topic_slug = ? ORDER BY valid_to IS NOT NULL, ingested_at DESC LIMIT 80",
                (clean_slug,),
            ).fetchall()
        ]
        decisions = [
            _row_to_decision(r)
            for r in conn.execute(
                "SELECT * FROM decisions WHERE topic_slug = ? ORDER BY created_at DESC LIMIT 40",
                (clean_slug,),
            ).fetchall()
        ]
        conflicts = [
            _row_to_conflict(r)
            for r in conn.execute(
                "SELECT * FROM conflicts WHERE topic_slug = ? ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'prototyping' THEN 1 WHEN 'escalated_chair' THEN 2 ELSE 3 END, created_at DESC LIMIT 30",
                (clean_slug,),
            ).fetchall()
        ]
        questions = [
            _row_to_question(r)
            for r in conn.execute(
                "SELECT * FROM targeted_questions WHERE topic_slug = ? ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, blocking DESC, created_at DESC LIMIT 40",
                (clean_slug,),
            ).fetchall()
        ]
        ideas = [
            _row_to_idea(r)
            for r in conn.execute(
                "SELECT * FROM improvement_ideas WHERE source_topic_slug = ? ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, impact_score DESC, created_at DESC LIMIT 40",
                (clean_slug,),
            ).fetchall()
        ]
        actor_counts = {"human": 0, "ai": 0, "system": 0}
        for r in conn.execute(
            "SELECT actor_type, COUNT(*) AS cnt FROM memory_events WHERE topic_slug = ? GROUP BY actor_type",
            (clean_slug,),
        ).fetchall():
            if r["actor_type"] in actor_counts:
                actor_counts[r["actor_type"]] = int(r["cnt"])
        return {
            "events": events,
            "decisions": decisions,
            "conflicts": conflicts,
            "questions": questions,
            "ideas": ideas,
            "actorCounts": actor_counts,
        }


def _extract_keywords(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in _TOKEN_RE.findall(text or "")
        if tok.lower() not in _STOP_WORDS and len(tok) >= 3
    }


def consolidate_memory(root: Path) -> dict[str, Any]:
    """Sleep-Time 統合: 非破壊でトピック横断の related_topic エッジを張り、置換済イベントの重要度を減衰させる。"""
    edges_added = 0
    with _locked_db(root) as conn:
        rows = conn.execute(
            "SELECT event_id, topic_slug, title, content FROM memory_events WHERE valid_to IS NULL ORDER BY ingested_at DESC LIMIT 200"
        ).fetchall()
        kw_map: list[tuple[str, str, set[str]]] = [
            (r["event_id"], r["topic_slug"], _extract_keywords(f"{r['title']} {r['content'][:500]}"))
            for r in rows
        ]
        for i in range(len(kw_map)):
            eid_a, slug_a, kws_a = kw_map[i]
            if not kws_a:
                continue
            for j in range(i + 1, len(kw_map)):
                eid_b, slug_b, kws_b = kw_map[j]
                if slug_a == slug_b or not kws_b:
                    continue
                shared = kws_a & kws_b
                if len(shared) >= 2:
                    weight = min(1.0, len(shared) / 6.0)
                    src, dst = (eid_a, eid_b) if eid_a < eid_b else (eid_b, eid_a)
                    if _add_edge_conn(conn, src, dst, "related_topic", weight=weight):
                        edges_added += 1

        # 置換済み履歴は絶対に削除せず、検索優先度（salience）のみ減衰させる
        conn.execute("UPDATE memory_events SET salience = MAX(0.1, salience * 0.85) WHERE valid_to IS NOT NULL")

        active_events = int(conn.execute("SELECT COUNT(*) FROM memory_events WHERE valid_to IS NULL").fetchone()[0])
        superseded_events = int(conn.execute("SELECT COUNT(*) FROM memory_events WHERE valid_to IS NOT NULL").fetchone()[0])
        total_decisions = int(conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0])
        return {
            "edgesAdded": edges_added,
            "activeEvents": active_events,
            "supersededEvents": superseded_events,
            "totalDecisions": total_decisions,
        }
