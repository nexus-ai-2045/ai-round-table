"""外部知識基盤 (nexus-memory-graph) / 設計意図メモリ (sqlew) / Kanary 音声起票ブリッジ。

設計原則:
- 二重実装禁止: 外部知識収集・連想グラフは nexus-memory-graph 側へ委譲し、こちらからは読取りのみ
- Fail-Open: 未起動・タイムアウト (既定 3.0s) でも円卓コアは絶対に止めない
- 冪等同期: sqlew 同期失敗時は pending 状態を返して Git 正本への保存自体は成功させる
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class KnowledgeLookupResult:
    status: str  # "ok" | "unavailable" | "timeout"
    hits: list[dict[str, Any]]
    detail: str


class NexusMemoryGraphBridge:
    """nexus-memory-graph ローカル MCP / HTTP への読取り専用・3秒 Fail-Open ブリッジ。"""

    def __init__(
        self,
        endpoint: str | None = None,
        timeout_seconds: float = 3.0,
        max_hits: int = 5,
        max_chars: int = 2400,
    ) -> None:
        self.endpoint = endpoint
        self.timeout_seconds = timeout_seconds
        self.max_hits = max_hits
        self.max_chars = max_chars

    def search_knowledge(self, query: str, min_trust_tier: str = "T2") -> KnowledgeLookupResult:
        if not self.endpoint:
            return KnowledgeLookupResult("unavailable", [], "nexus-memory-graph endpoint 未設定 (Fail-Open)")
        payload = json.dumps({
            "tool": "search_knowledge",
            "arguments": {"query": query, "min_trust_tier": min_trust_tier, "limit": self.max_hits},
        }).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except TimeoutError:
            return KnowledgeLookupResult("timeout", [], "nexus-memory-graph タイムアウト (Fail-Open)")
        except (OSError, urllib.error.URLError, ValueError) as exc:
            return KnowledgeLookupResult("unavailable", [], f"nexus-memory-graph 未接続 (Fail-Open: {type(exc).__name__})")

        hits_raw = raw.get("hits") if isinstance(raw, dict) else None
        if not isinstance(hits_raw, list):
            return KnowledgeLookupResult("ok", [], "ヒットなし")

        bounded: list[dict[str, Any]] = []
        used_chars = 0
        for item in hits_raw[: self.max_hits]:
            if not isinstance(item, dict):
                continue
            excerpt = str(item.get("excerpt") or "")
            if used_chars + len(excerpt) > self.max_chars:
                remaining = max(0, self.max_chars - used_chars)
                excerpt = excerpt[:remaining]
            used_chars += len(excerpt)
            bounded.append({
                "source": "nexus-memory-graph",
                "uri": str(item.get("uri") or ""),
                "trust_tier": str(item.get("trust_tier") or min_trust_tier),
                "excerpt": excerpt,
            })
            if used_chars >= self.max_chars:
                break
        return KnowledgeLookupResult("ok", bounded, f"{len(bounded)}件取得")


class SqlewSyncBridge:
    """sqlew 設計意図メモリへの冪等同期ブリッジ。"""

    def __init__(self, endpoint: str | None = None, timeout_seconds: float = 3.0) -> None:
        self.endpoint = endpoint
        self.timeout_seconds = timeout_seconds

    def sync_decision(self, decision_record: dict[str, Any]) -> dict[str, Any]:
        if not self.endpoint:
            return {"sqlew_sync_status": "pending", "detail": "sqlew endpoint 未設定（Git 正本へ保全済み）"}
        payload = json.dumps({
            "idempotency_key": decision_record.get("id"),
            "spec_version": decision_record.get("spec_version"),
            "text": decision_record.get("text"),
            "reason": decision_record.get("reason"),
            "rejected_alternatives": decision_record.get("rejected_alternatives", []),
            "constraints": decision_record.get("constraints", []),
        }, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                if 200 <= resp.status < 300:
                    return {"sqlew_sync_status": "synced", "detail": "sqlew 同期完了"}
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            return {"sqlew_sync_status": "pending", "detail": f"sqlew 未接続のため pending ({type(exc).__name__})"}
        return {"sqlew_sync_status": "pending", "detail": "sqlew 応答エラーのため pending"}


def draft_topic_from_kanary_json(kanary_payload: dict[str, Any]) -> dict[str, Any]:
    """Kanary CLI (`kanary recordings show <id>`) の JSON から 1 議題ドラフトを生成する。"""
    meta = kanary_payload.get("metadata") if isinstance(kanary_payload.get("metadata"), dict) else {}
    title = str(meta.get("title") or "音声起票トピック").strip()
    transcript = kanary_payload.get("transcript") if isinstance(kanary_payload.get("transcript"), dict) else {}
    segments = transcript.get("segments") if isinstance(transcript.get("segments"), list) else []

    lines: list[str] = []
    for seg in segments[:40]:
        if not isinstance(seg, dict):
            continue
        text = str(seg.get("text") or "").strip()
        if text:
            speaker = str(seg.get("track") or "speaker")
            lines.append(f"- [{speaker}] {text}")

    return {
        "title": title,
        "source": "kanary-voice",
        "recording_id": str(meta.get("id") or ""),
        "prompt": "\n".join(lines) if lines else title,
        "segment_count": len(segments),
    }
