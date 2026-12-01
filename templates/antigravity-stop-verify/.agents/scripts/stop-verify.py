#!/usr/bin/env python3
"""Antigravity Stop hook: runs project verification only on real edits."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT_SEC = 35.0
DEFAULT_TOTAL_BUDGET_SEC = 75.0
MAX_ERROR_LINES = 15
MAX_ERROR_CHARS = 2000

CommandSpec = list[str] | str


def _stop() -> dict[str, str]:
    return {"decision": "stop"}


def _continue(reason: str) -> dict[str, str]:
    return {"decision": "continue", "reason": reason}


def load_config(cwd: Path) -> dict[str, Any] | None:
    """Load optional .agents/verify-cmds.json; return None on malformed config."""
    defaults: dict[str, Any] = {
        "commands": None,
        "timeout_sec": DEFAULT_TIMEOUT_SEC,
        "total_budget_sec": DEFAULT_TOTAL_BUDGET_SEC,
        "require_git": True,
        "run_when_clean": False,
    }
    cfg_path = cwd / ".agents" / "verify-cmds.json"
    if not cfg_path.is_file():
        return defaults

    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None

    cfg = dict(defaults)
    if "commands" in raw and raw["commands"] is not None:
        cmds = raw["commands"]
        if not isinstance(cmds, list):
            return None
        normalized: list[CommandSpec] = []
        for item in cmds:
            if isinstance(item, str) and item.strip():
                normalized.append(item)
            elif isinstance(item, list) and item and all(isinstance(x, str) and x for x in item):
                normalized.append(item)
            else:
                return None
        cfg["commands"] = normalized

    for num_key in ("timeout_sec", "total_budget_sec"):
        if num_key in raw and raw[num_key] is not None:
            val = raw[num_key]
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
                return None
            cfg[num_key] = float(val)

    for bool_key in ("require_git", "run_when_clean"):
        if bool_key in raw and raw[bool_key] is not None:
            if not isinstance(raw[bool_key], bool):
                return None
            cfg[bool_key] = raw[bool_key]

    return cfg


def has_workspace_changes(cwd: Path) -> bool | None:
    """Return True if git repo has edits, False if clean, or None if not git."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=normal"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return bool(proc.stdout.strip())


def _detect_js_commands(cwd: Path) -> list[CommandSpec]:
    pkg_path = cwd / "package.json"
    if not pkg_path.is_file():
        return []
    try:
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
    if not isinstance(scripts, dict):
        return []

    if (cwd / "pnpm-lock.yaml").is_file():
        pm = "pnpm"
    elif (cwd / "yarn.lock").is_file():
        pm = "yarn"
    elif (cwd / "bun.lock").is_file() or (cwd / "bun.lockb").is_file():
        pm = "bun"
    else:
        pm = "npm"

    cmds: list[CommandSpec] = []
    build_script = scripts.get("build")
    if isinstance(build_script, str) and build_script.strip():
        cmds.append([pm, "run", "build"])

    test_script = scripts.get("test")
    if isinstance(test_script, str) and test_script.strip():
        lowered = test_script.lower()
        if "vitest" in lowered and "--run" not in test_script and "vitest run" not in lowered:
            cmds.append([pm, "test", "--", "--run"])
        else:
            cmds.append([pm, "test"])
    return cmds


def detect_commands(cwd: Path) -> list[CommandSpec]:
    """Auto-detect verification commands from repository markers."""
    if (cwd / "scripts" / "check.py").is_file():
        return [[sys.executable, "scripts/check.py"]]

    js_cmds = _detect_js_commands(cwd)
    if js_cmds:
        return js_cmds

    if (cwd / "Cargo.toml").is_file():
        return [["cargo", "test", "--quiet"]]

    if (cwd / "go.mod").is_file():
        return [["go", "test", "./..."]]

    if ((cwd / "pyproject.toml").is_file() or (cwd / "pytest.ini").is_file()) and shutil.which("pytest"):
        return [["pytest", "-q"]]

    return []


def _format_failure_tail(stdout: str | None, stderr: str | None) -> str:
    combined = ((stdout or "") + "\n" + (stderr or "")).strip()
    lines = [line for line in combined.splitlines() if line.strip()]
    tail = "\n".join(lines[-MAX_ERROR_LINES:])
    if len(tail) > MAX_ERROR_CHARS:
        tail = tail[-MAX_ERROR_CHARS:]
    return tail or "(no output)"


def run_verification(
    payload: Mapping[str, Any],
    *,
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Evaluate a Stop hook payload and run verification when appropriate."""
    active_env = env if env is not None else os.environ
    if active_env.get("SKIP_STOP_VERIFY") == "1":
        return _stop()

    if payload.get("terminationReason") != "NO_TOOL_CALL" or payload.get("continuationActive"):
        return _stop()

    raw_cwd = payload.get("cwd")
    cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd else Path.cwd()
    if not cwd.is_dir():
        return _stop()

    config = load_config(cwd)
    if config is None:
        return _stop()

    changed = has_workspace_changes(cwd)
    if changed is None:
        if config["require_git"]:
            return _stop()
    elif not changed and not config["run_when_clean"]:
        return _stop()

    commands = config["commands"] if config["commands"] is not None else detect_commands(cwd)
    if not commands:
        return _stop()

    child_env = dict(active_env)
    child_env["CI"] = "1"
    timeout_sec = float(config["timeout_sec"])
    deadline = time.monotonic() + float(config["total_budget_sec"])

    for cmd in commands:
        remaining = deadline - time.monotonic()
        if remaining <= 1.0:
            return _stop()

        cmd_timeout = min(timeout_sec, remaining)
        use_shell = isinstance(cmd, str)
        cmd_display = cmd if use_shell else " ".join(cmd)

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(cwd),
                env=child_env,
                shell=use_shell,
                capture_output=True,
                text=True,
                timeout=cmd_timeout,
            )
        except subprocess.TimeoutExpired:
            secs = max(1, int(round(cmd_timeout)))
            return _continue(
                f"Stop-hook check timed out after {secs}s (`{cmd_display}`). "
                "Check for watch mode or slow tests, or configure `.agents/verify-cmds.json`."
            )
        except OSError:
            return _stop()

        if proc.returncode != 0:
            tail = _format_failure_tail(proc.stdout, proc.stderr)
            return _continue(
                f"Stop-hook check failed (`{cmd_display}`, exit {proc.returncode}). "
                f"Fix before finishing:\n{tail}"
            )

    return _stop()


def main() -> int:
    if os.environ.get("SKIP_STOP_VERIFY") == "1":
        print(json.dumps(_stop()))
        return 0

    try:
        payload = json.loads(sys.stdin.read() or "")
    except ValueError:
        print(json.dumps(_stop()))
        return 0

    if not isinstance(payload, dict):
        print(json.dumps(_stop()))
        return 0

    result = run_verification(payload)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
