"""全 AI 席を統一規格で扱う SeatAdapter 層と残量プローブ。

v2.0 設計書 §5.2 準拠:
- 未送信確定エラー（health NG / 未起動等）のみ下位 Tier（ManualTier3）へ安全縮退する
- 送達成否が曖昧な DeliveryUnknownError は絶対に自動再送・自動縮退せず停止する
"""
from __future__ import annotations

import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol


class DeliveryUnknownError(RuntimeError):
    """送信要求が到達したか不明な状態。自動再送・自動縮退は厳禁。"""


class PreflightUnavailableError(RuntimeError):
    """送信前に経路不可が確定したエラー。ManualTier3 への安全縮退を許可。"""


@dataclass(frozen=True)
class AdapterHealth:
    provider: str
    tier: int
    available: bool
    transport: str
    detail: str


@dataclass(frozen=True)
class UsageHint:
    provider: str
    used_percent: int | None
    remaining_label: str
    reset_at_label: str
    source: str


@dataclass(frozen=True)
class DispatchReceipt:
    invocation_id: str
    provider: str
    transport: str
    tier: int
    status: str  # "delivered" | "queued_manual" | "delivery-unknown"
    detail: str
    fallback_from: str | None = None
    dispatched_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SeatAdapter(Protocol):
    provider: str
    tier: int
    capabilities: frozenset[str]

    def health(self) -> AdapterHealth: ...
    def usage_status(self) -> UsageHint: ...
    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True) -> DispatchReceipt: ...


class _BaseLocalAdapter:
    provider: str = "other"
    tier: int = 1
    capabilities: frozenset[str] = frozenset({"send", "poll", "collect"})

    def usage_status(self) -> UsageHint:
        return UsageHint(
            provider=self.provider,
            used_percent=None,
            remaining_label="未取得",
            reset_at_label="--",
            source="unprobed",
        )


def parse_agy_usage_tsv(output: str, *, now: datetime | None = None) -> UsageHint | None:
    """`agy usage` の TSV 出力から最も制約の厳しい Gemini 残量枠を抽出する。"""
    candidates: list[tuple[int, int, str, str]] = []  # (priority, remaining_pct, label, reset_iso)
    for raw_line in (output or "").splitlines():
        parts = [p.strip() for p in raw_line.split("\t")]
        if len(parts) < 3:
            continue
        group, window_name, pct_raw = parts[0], parts[1], parts[2]
        reset_iso = parts[3] if len(parts) >= 4 else ""
        if "gemini" not in group.lower():
            continue
        m = re.search(r"(\d+)\s*%", pct_raw)
        if not m:
            continue
        remaining = max(0, min(100, int(m.group(1))))
        is_5h = "five hour" in window_name.lower() or "5h" in window_name.lower()
        priority = 0 if is_5h else 1
        tag = "5h" if is_5h else "週"
        candidates.append((priority, remaining, f"残 {remaining}% ({tag})", reset_iso))

    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], x[1]))
    _, remaining, rem_label, reset_iso = candidates[0]
    used_pct = max(0, min(100, 100 - remaining))

    reset_label = "--"
    if reset_iso:
        try:
            ref_now = now or datetime.now(timezone.utc)
            dt = datetime.fromisoformat(reset_iso.replace("Z", "+00:00"))
            diff_sec = int((dt - ref_now).total_seconds())
            if diff_sec <= 0:
                reset_label = "まもなく"
            elif diff_sec < 3600:
                reset_label = f"あと {max(1, diff_sec // 60)}m"
            elif diff_sec < 86400:
                reset_label = f"あと {diff_sec // 3600}h {(diff_sec % 3600) // 60}m"
            else:
                reset_label = f"あと {diff_sec // 86400}d"
        except ValueError:
            reset_label = reset_iso[:10]

    return UsageHint(
        provider="antigravity",
        used_percent=used_pct,
        remaining_label=rem_label,
        reset_at_label=reset_label,
        source="agy-cli",
    )


class AntigravitySeatAdapter(_BaseLocalAdapter):
    provider = "antigravity"
    tier = 1
    capabilities = frozenset({"list_seats", "send", "poll", "collect", "usage"})

    def __init__(
        self,
        endpoint: str = "http://127.0.0.1:42424",
        agy_bin: str | None = None,
        cache_ttl_seconds: float = 60.0,
    ) -> None:
        self.endpoint = endpoint
        self._agy_bin = agy_bin
        self._cache_ttl = cache_ttl_seconds
        self._lock = threading.Lock()
        self._cached_usage: UsageHint | None = None
        self._cached_at: float = 0.0
        self._refreshing: bool = False

    def _refresh_usage_async(self, binary: str) -> None:
        def _worker() -> None:
            parsed: UsageHint | None = None
            try:
                proc = subprocess.run(
                    [binary, "usage"],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                )
                if proc.returncode == 0:
                    parsed = parse_agy_usage_tsv(proc.stdout)
            except (OSError, subprocess.SubprocessError):
                parsed = None
            with self._lock:
                if parsed is not None:
                    self._cached_usage = parsed
                self._cached_at = time.monotonic()
                self._refreshing = False

        threading.Thread(target=_worker, daemon=True).start()

    def usage_status(self) -> UsageHint:
        binary = self._agy_bin or shutil.which("agy") or str(Path.home() / ".local" / "bin" / "agy")
        if not Path(binary).exists():
            return super().usage_status()
        now = time.monotonic()
        with self._lock:
            cached = self._cached_usage
            stale = (now - self._cached_at) >= self._cache_ttl or self._cached_at == 0.0
            if stale and not self._refreshing:
                self._refreshing = True
                self._refresh_usage_async(binary)
        return cached if cached is not None else UsageHint(
            provider=self.provider,
            used_percent=None,
            remaining_label="計測中...",
            reset_at_label="--",
            source="agy-cli-pending",
        )

    def health(self) -> AdapterHealth:
        app_exists = Path("/Applications/Antigravity.app").exists()
        if not app_exists:
            return AdapterHealth(self.provider, self.tier, False, "antigravity-http", "Antigravity.app 未検出")
        try:
            req = urllib.request.Request(f"{self.endpoint}/health", method="GET")
            with urllib.request.urlopen(req, timeout=0.35) as resp:
                if resp.status == 200:
                    return AdapterHealth(self.provider, self.tier, True, "antigravity-http", "ローカル HTTP 応答あり")
        except (OSError, urllib.error.URLError):
            pass
        return AdapterHealth(self.provider, self.tier, True, "antigravity-local", "アプリ検出（HTTP未待受時はファイル連携）")

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True) -> DispatchReceipt:
        h = self.health()
        if not h.available:
            raise PreflightUnavailableError(h.detail)
        if not dry_run:
            return DispatchReceipt(
                invocation_id=invocation_id,
                provider=self.provider,
                transport=h.transport,
                tier=self.tier,
                status="queued_manual",
                detail="Antigravity 実送信ワーカー未接続のためキュー待機",
            )
        return DispatchReceipt(
            invocation_id=invocation_id,
            provider=self.provider,
            transport=h.transport,
            tier=self.tier,
            status="queued_manual",
            detail="Antigravity 席へ準備済み",
        )


class ClaudeSeatAdapter(_BaseLocalAdapter):
    provider = "claude"
    tier = 1
    capabilities = frozenset({"list_seats", "send", "poll", "collect"})

    def health(self) -> AdapterHealth:
        app_exists = Path("/Applications/Claude.app").exists()
        cli_exists = shutil.which("claude") is not None
        if app_exists or cli_exists:
            detail = "Claude.app / claude-socket 利用可能" if app_exists else "claude CLI 利用可能"
            return AdapterHealth(self.provider, self.tier, True, "claude-socket", detail)
        return AdapterHealth(self.provider, self.tier, False, "claude-socket", "Claude 未検出")

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True) -> DispatchReceipt:
        h = self.health()
        if not h.available:
            raise PreflightUnavailableError(h.detail)
        return DispatchReceipt(
            invocation_id=invocation_id,
            provider=self.provider,
            transport="claude-socket",
            tier=self.tier,
            status="queued_manual",
            detail="Claude 席へ準備済み" if dry_run else "claude-socket 実送信ワーカー未接続のためキュー待機",
        )


class CodexSeatAdapter(_BaseLocalAdapter):
    provider = "codex"
    tier = 1
    capabilities = frozenset({"list_seats", "send", "poll", "collect", "usage", "worktree"})

    _USAGE_RE = re.compile(
        r"post sampling token usage .*?"
        r"estimated_token_count=Some\((?P<estimated>\d+)\)\s+"
        r"auto_compact_limit=(?P<limit>\d+)"
    )

    def __init__(self, logs_db_path: Path | None = None) -> None:
        self._logs_db_path = logs_db_path or (Path.home() / ".codex" / "logs_2.sqlite")

    def health(self) -> AdapterHealth:
        cli_exists = shutil.which("codex") is not None
        app_exists = Path("/Applications/ChatGPT.app").exists()
        if cli_exists or app_exists:
            return AdapterHealth(self.provider, self.tier, True, "codex-queue", "codex-queue 利用可能")
        return AdapterHealth(self.provider, self.tier, False, "codex-queue", "Codex / ChatGPT 未検出")

    def usage_status(self) -> UsageHint:
        if not self._logs_db_path.exists():
            return super().usage_status()
        try:
            conn = sqlite3.connect(f"{self._logs_db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.2)
            try:
                rows = conn.execute(
                    """
                    SELECT feedback_log_body
                    FROM logs
                    WHERE target = 'codex_core::codex'
                      AND feedback_log_body LIKE '%post sampling token usage%'
                    ORDER BY ts DESC, id DESC
                    LIMIT 30
                    """
                ).fetchall()
            finally:
                conn.close()
        except sqlite3.Error:
            return super().usage_status()

        for (body,) in rows:
            m = self._USAGE_RE.search(body or "")
            if not m:
                continue
            estimated = int(m.group("estimated"))
            limit = int(m.group("limit"))
            if limit <= 0:
                continue
            pct = max(0, min(100, round((estimated / limit) * 100)))
            left_k = max(0, (limit - estimated) // 1000)
            return UsageHint(
                provider=self.provider,
                used_percent=pct,
                remaining_label=f"残 ~{left_k}k tok",
                reset_at_label="auto-compact",
                source="codex-sqlite",
            )
        return super().usage_status()

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True) -> DispatchReceipt:
        h = self.health()
        if not h.available:
            raise PreflightUnavailableError(h.detail)
        return DispatchReceipt(
            invocation_id=invocation_id,
            provider=self.provider,
            transport="codex-queue",
            tier=self.tier,
            status="queued_manual",
            detail="codex-queue へ準備済み" if dry_run else "codex-queue 実送信ワーカー未接続のためキュー待機",
        )


class AcpSeatAdapter(_BaseLocalAdapter):
    tier = 1
    capabilities = frozenset({"send", "poll", "collect", "worktree"})

    def __init__(self, provider: str, cli_name: str, app_path: str) -> None:
        self.provider = provider
        self._cli_name = cli_name
        self._app_path = Path(app_path)

    def health(self) -> AdapterHealth:
        if shutil.which(self._cli_name) is not None or self._app_path.exists():
            return AdapterHealth(self.provider, self.tier, True, f"{self.provider}-acp", f"{self.provider} ACP/アプリ検出")
        return AdapterHealth(self.provider, self.tier, False, f"{self.provider}-acp", f"{self.provider} 未検出")

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True) -> DispatchReceipt:
        h = self.health()
        if not h.available:
            raise PreflightUnavailableError(h.detail)
        return DispatchReceipt(
            invocation_id=invocation_id,
            provider=self.provider,
            transport=h.transport,
            tier=self.tier,
            status="queued_manual",
            detail=f"{self.provider} ACP へ準備済み" if dry_run else f"{self.provider} ACP 実送信ワーカー未接続のためキュー待機",
        )


class ChatGPTShortcutsAdapter(_BaseLocalAdapter):
    provider = "chatgpt"
    tier = 2
    capabilities = frozenset({"send"})

    def health(self) -> AdapterHealth:
        has_shortcuts = shutil.which("shortcuts") is not None
        has_app = Path("/Applications/ChatGPT.app").exists()
        if has_shortcuts and has_app:
            return AdapterHealth(self.provider, self.tier, True, "macos-shortcuts", "Shortcuts + ChatGPT.app 利用可能")
        return AdapterHealth(self.provider, self.tier, False, "macos-shortcuts", "Shortcuts または ChatGPT.app 未検出")

    def dispatch(self, *, invocation_id: str, topic_slug: str, instruction: str, dry_run: bool = True) -> DispatchReceipt:
        h = self.health()
        if not h.available:
            raise PreflightUnavailableError(h.detail)
        return DispatchReceipt(
            invocation_id=invocation_id,
            provider=self.provider,
            transport="macos-shortcuts",
            tier=self.tier,
            status="queued_manual" if dry_run else "delivered",
            detail="ChatGPT Shortcuts 準備済み",
        )


class ManualTier3SeatAdapter(_BaseLocalAdapter):
    provider = "manual"
    tier = 3
    capabilities = frozenset({"send", "collect"})

    def health(self) -> AdapterHealth:
        return AdapterHealth(self.provider, self.tier, True, "manual-tier3", "手動リレー常時利用可能")

    def dispatch(
        self,
        *,
        invocation_id: str,
        topic_slug: str,
        instruction: str,
        dry_run: bool = True,
        target_provider: str | None = None,
        fallback_from: str | None = None,
    ) -> DispatchReceipt:
        return DispatchReceipt(
            invocation_id=invocation_id,
            provider=target_provider or self.provider,
            transport="manual-tier3",
            tier=3,
            status="queued_manual",
            detail="Tier 3 手動リレーへ安全縮退（クリップボード/貼付待ち）",
            fallback_from=fallback_from,
        )


class AdapterRegistry:
    """全 AI アダプタの集約・残量プローブ・安全縮退ディスパッチを担う。"""

    def __init__(self, adapters: dict[str, SeatAdapter] | None = None) -> None:
        self._manual = ManualTier3SeatAdapter()
        self._adapters: dict[str, SeatAdapter] = adapters or {
            "antigravity": AntigravitySeatAdapter(),
            "claude": ClaudeSeatAdapter(),
            "codex": CodexSeatAdapter(),
            "cursor": AcpSeatAdapter("cursor", "cursor-agent", "/Applications/Cursor.app"),
            "grok": AcpSeatAdapter("grok", "grok", "/Applications/Grok Bot.app"),
            "chatgpt": ChatGPTShortcutsAdapter(),
        }

    def list_health(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for key in sorted(self._adapters):
            adapter = self._adapters[key]
            h = adapter.health()
            rows.append({
                "provider": h.provider,
                "tier": h.tier,
                "available": h.available,
                "transport": h.transport,
                "capabilities": sorted(adapter.capabilities),
                "detail": h.detail,
            })
        return rows

    def list_usage(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for key in ("antigravity", "claude", "codex", "cursor", "grok"):
            adapter = self._adapters.get(key)
            if adapter is None:
                continue
            u = adapter.usage_status()
            rows.append({
                "id": f"u-{key}",
                "provider": key,
                "usedPercent": u.used_percent if u.used_percent is not None else 0,
                "remainingLabel": u.remaining_label,
                "resetAtLabel": u.reset_at_label,
                "source": u.source,
            })
        return rows

    def dispatch_with_safe_fallback(
        self,
        *,
        provider: str,
        invocation_id: str,
        topic_slug: str,
        instruction: str,
        dry_run: bool = True,
    ) -> DispatchReceipt:
        adapter = self._adapters.get(provider)
        if adapter is None:
            return self._manual.dispatch(
                invocation_id=invocation_id,
                topic_slug=topic_slug,
                instruction=instruction,
                dry_run=True,
                target_provider=provider,
                fallback_from=f"unknown:{provider}",
            )
        try:
            return adapter.dispatch(
                invocation_id=invocation_id,
                topic_slug=topic_slug,
                instruction=instruction,
                dry_run=dry_run,
            )
        except DeliveryUnknownError:
            # 鉄則: 送達成否が曖昧なら絶対に自動縮退・自動再送しない
            return DispatchReceipt(
                invocation_id=invocation_id,
                provider=provider,
                transport=f"{provider}-ambiguous",
                tier=adapter.tier,
                status="delivery-unknown",
                detail="送達成否が不明のため自動再送・自動縮退を停止しました（人間確認が必要）",
            )
        except PreflightUnavailableError as exc:
            return self._manual.dispatch(
                invocation_id=invocation_id,
                topic_slug=topic_slug,
                instruction=instruction,
                dry_run=True,
                target_provider=provider,
                fallback_from=f"{provider}:{exc}",
            )
