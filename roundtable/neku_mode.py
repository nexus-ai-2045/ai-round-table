"""pstack × neku-mode の進行ルーターと AEL 検証ゲート。

1セッションの入力から、議題モードに応じた役割別ディスパッチパケットを生成し、
必要に応じた停止ゲートと決定論的仕様チェック (`ael check`) を紐付ける。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RoleAssignment:
    provider: str
    role: str
    focus: str


@dataclass(frozen=True)
class NekuModeSpec:
    mode_key: str
    label: str
    pstack_flow: tuple[str, ...]
    require_decision_gate: bool
    require_ael_check: bool
    default_roles: tuple[RoleAssignment, ...]


MODE_SPECS: dict[str, NekuModeSpec] = {
    "design": NekuModeSpec(
        mode_key="design",
        label="設計",
        pstack_flow=("sharpen", "architect", "why", "interrogate", "teach"),
        require_decision_gate=True,
        require_ael_check=True,
        default_roles=(
            RoleAssignment("antigravity", "司令塔・統合", "既存コード横断と全体整合性"),
            RoleAssignment("claude", "構造設計", "データ境界・不変条件・長期保守性"),
            RoleAssignment("codex", "実装妥当性", "最小垂直スライスとテスト容易性"),
            RoleAssignment("grok", "逆張りレビュー", "見落としリスク・代替案・前提批判"),
        ),
    ),
    "research": NekuModeSpec(
        mode_key="research",
        label="調査",
        pstack_flow=("how", "why", "bro", "teach"),
        require_decision_gate=False,
        require_ael_check=False,
        default_roles=(
            RoleAssignment("antigravity", "コード・公式調査", "一次情報とローカル既存資産の照合"),
            RoleAssignment("grok", "最新動向・比較", "先行事例・代替 OSS・落とし穴"),
            RoleAssignment("claude", "要点構造化", "判断軸の整理と未確認点の切り分け"),
        ),
    ),
    "implement": NekuModeSpec(
        mode_key="implement",
        label="実装",
        pstack_flow=("poteto-mode", "interrogate"),
        require_decision_gate=True,
        require_ael_check=True,
        default_roles=(
            RoleAssignment("codex", "隔離実装", "採用 Spec vN に従う worktree 実装と単体テスト"),
            RoleAssignment("cursor", "UI・リファクタ", "フロント実装と差分クリーンアップ"),
            RoleAssignment("claude", "独立レビュー", "仕様逸脱・回帰リスク・境界チェック"),
        ),
    ),
    "review": NekuModeSpec(
        mode_key="review",
        label="レビュー",
        pstack_flow=("interrogate", "adversary"),
        require_decision_gate=True,
        require_ael_check=True,
        default_roles=(
            RoleAssignment("claude", "設計・契約監査", "ADR/仕様との整合・破壊的変更チェック"),
            RoleAssignment("grok", "敵対的レビュー", "失敗モード・エッジケース・競合状態の指摘"),
            RoleAssignment("codex", "テスト・検証監査", "再現テスト網羅性と回帰確認"),
        ),
    ),
}

_LABEL_TO_KEY = {spec.label: key for key, spec in MODE_SPECS.items()}

_PLAYBOOK_BY_MODE: dict[str, str] = {
    "design": "feature",
    "research": "investigation",
    "implement": "feature",
    "review": "shipping",
}

_NEX_MODE_ALIASES: dict[str, str] = {
    "feature": "design",
    "investigation": "research",
    "bug-fix": "implement",
    "bugfix": "implement",
    "refactoring": "implement",
    "shipping": "review",
    "修正": "implement",
    "マージ": "review",
    "pr": "review",
}


def resolve_mode(mode_name: str) -> NekuModeSpec:
    normalized = (mode_name or "").strip().lower()
    if normalized in MODE_SPECS:
        return MODE_SPECS[normalized]
    if mode_name in _LABEL_TO_KEY:
        return MODE_SPECS[_LABEL_TO_KEY[mode_name]]
    if normalized in _NEX_MODE_ALIASES:
        return MODE_SPECS[_NEX_MODE_ALIASES[normalized]]
    if mode_name in _NEX_MODE_ALIASES:
        return MODE_SPECS[_NEX_MODE_ALIASES[mode_name]]
    return MODE_SPECS["design"]


def discover_nex_mode_skill(search_dirs: list[Path] | None = None) -> dict[str, Any]:
    """nexus-ai-skills 由来の最新 nex-mode スキルを Fail-Open で検出する。"""
    if search_dirs is not None:
        candidates = list(search_dirs)
    else:
        candidates = []
        env_dir = os.environ.get("NEX_MODE_SKILL_DIR")
        if env_dir:
            candidates.append(Path(env_dir))
        home = Path.home()
        candidates.extend([
            home / ".agents" / "skills" / "nex-mode",
            home / ".claude" / "skills" / "nex-mode",
        ])

    for candidate in candidates:
        skill_md = candidate / "SKILL.md"
        if skill_md.is_file():
            has_find_steps = (candidate / "scripts" / "find_steps.py").is_file()
            return {
                "available": True,
                "skill_name": "nex-mode",
                "has_find_steps": has_find_steps,
            }
    return {
        "available": False,
        "skill_name": "nex-mode",
        "has_find_steps": False,
    }


def build_role_packets(
    *,
    topic_slug: str,
    prompt: str,
    mode_name: str,
    providers: list[str] | None = None,
    repos: list[str] | None = None,
) -> dict[str, Any]:
    """1セッション入力を各席の役割別パケットへ展開する。"""
    spec = resolve_mode(mode_name)
    role_map = {r.provider: r for r in spec.default_roles}
    target_providers = providers if providers else [r.provider for r in spec.default_roles]
    repo_list = repos or []

    packets: list[dict[str, Any]] = []
    for prov in target_providers:
        assigned = role_map.get(
            prov,
            RoleAssignment(prov, "追加視点", "独立した立場からの補足提案・検証"),
        )
        packets.append({
            "provider": prov,
            "role": assigned.role,
            "focus": assigned.focus,
            "pstack_flow": list(spec.pstack_flow),
            "topic_slug": topic_slug,
            "repos": repo_list,
            "instruction": (
                f"[{spec.label} / {assigned.role}] {assigned.focus}の観点で回答してください。"
                f" 対象リポ: {', '.join(repo_list) if repo_list else '(指定なし)'}\n\n{prompt}"
            ),
        })

    return {
        "mode_key": spec.mode_key,
        "mode_label": spec.label,
        "playbook": _PLAYBOOK_BY_MODE.get(spec.mode_key, "feature"),
        "nex_mode_skill": discover_nex_mode_skill(),
        "pstack_flow": list(spec.pstack_flow),
        "require_decision_gate": spec.require_decision_gate,
        "require_ael_check": spec.require_ael_check,
        "packets": packets,
    }


def _read_git_meta(repo_path: Path) -> tuple[str | None, bool | None]:
    if not (repo_path / ".git").exists():
        return None, None
    head_sha: str | None = None
    dirty: bool | None = None
    try:
        r_head = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        if r_head.returncode == 0:
            head_sha = r_head.stdout.strip() or None
        r_stat = subprocess.run(
            ["git", "-C", str(repo_path), "status", "--porcelain"],
            capture_output=True, text=True, timeout=5,
        )
        if r_stat.returncode == 0:
            dirty = bool(r_stat.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return head_sha, dirty
    return head_sha, dirty


def _read_ael_version(binary: str) -> str | None:
    try:
        proc = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            return (proc.stdout or proc.stderr or "").strip().splitlines()[0][:80] or None
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    return None


def _count_ael_diagnostics(stdout: str) -> int | None:
    raw = (stdout or "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    if isinstance(parsed, dict):
        diags = parsed.get("diagnostics")
        if isinstance(diags, list):
            return len(diags)
        count = parsed.get("diagnostic_count")
        if isinstance(count, int):
            return count
    elif isinstance(parsed, list):
        return len(parsed)
    return None


def check_ael_spec(repo_path: Path, *, repo_name: str | None = None) -> dict[str, Any]:
    """対象リポジトリに .ael/ があり ael CLI が利用可能なら `ael check --json --no-daemon` を実行する。"""
    name = repo_name or repo_path.name
    head_sha, dirty = _read_git_meta(repo_path)
    ael_dir = repo_path / ".ael"
    if not ael_dir.exists():
        return {
            "repo": name,
            "head_sha": head_sha,
            "dirty": dirty,
            "ael_version": None,
            "exit_code": None,
            "diagnostic_count": None,
            "status": "not_configured",
            "detail": ".ael/ 未構成",
        }

    binary = shutil.which("ael") or str(Path.home() / ".local" / "bin" / "ael")
    if not Path(binary).exists() and shutil.which("ael") is None:
        return {
            "repo": name,
            "head_sha": head_sha,
            "dirty": dirty,
            "ael_version": None,
            "exit_code": None,
            "diagnostic_count": None,
            "status": "unavailable",
            "detail": "ael CLI 未インストール",
        }

    ael_version = _read_ael_version(binary)
    try:
        proc = subprocess.run(
            [binary, "check", "--json", "--no-daemon", "--root", str(repo_path)],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "repo": name,
            "head_sha": head_sha,
            "dirty": dirty,
            "ael_version": ael_version,
            "exit_code": None,
            "diagnostic_count": None,
            "status": "error",
            "detail": str(exc),
        }

    diag_count = _count_ael_diagnostics(proc.stdout)
    if proc.returncode == 0:
        status = "passed"
        detail = (proc.stdout or "ok").strip()[:400]
    elif proc.returncode == 3:
        status = "readonly_changed"
        detail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[:600]
    else:
        status = "failed"
        detail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[:600]

    return {
        "repo": name,
        "head_sha": head_sha,
        "dirty": dirty,
        "ael_version": ael_version,
        "exit_code": proc.returncode,
        "diagnostic_count": diag_count,
        "status": status,
        "detail": detail,
    }


def check_multi_repo_ael(
    repo_specs: list[dict[str, Any]],
    *,
    max_workers: int = 4,
    checker=None,
) -> dict[str, Any]:
    """複数リポの .ael/ 検査を並列実行し、未構成・失敗・dirty を厳格に集約する。"""
    if not repo_specs:
        return {"status": "not_configured", "detail": "対象リポ未指定", "repos": []}

    run_check = checker or check_ael_spec

    def _run_one(spec: dict[str, Any]) -> dict[str, Any]:
        name = str(spec.get("name") or "unknown").strip() or "unknown"
        raw_path = spec.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return {
                "repo": name,
                "head_sha": None,
                "dirty": None,
                "ael_version": None,
                "exit_code": None,
                "diagnostic_count": None,
                "status": "path_unavailable",
                "detail": "ローカルパス未設定",
            }
        path = Path(raw_path)
        if not path.is_dir():
            return {
                "repo": name,
                "head_sha": None,
                "dirty": None,
                "ael_version": None,
                "exit_code": None,
                "diagnostic_count": None,
                "status": "path_unavailable",
                "detail": "ローカルパス未検出",
            }
        return run_check(path, repo_name=name)

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(repo_specs)))) as pool:
        results = list(pool.map(_run_one, repo_specs))

    statuses = [str(r.get("status") or "error") for r in results]
    if any(st in ("failed", "error", "readonly_changed") for st in statuses):
        overall = "failed"
    elif any(st != "passed" for st in statuses):
        overall = "incomplete"
    elif any(bool(r.get("dirty")) for r in results):
        overall = "passed_dirty"
    else:
        overall = "passed"

    passed_n = sum(1 for st in statuses if st == "passed")
    return {
        "status": overall,
        "detail": f"{passed_n}/{len(results)} passed",
        "repos": results,
    }
