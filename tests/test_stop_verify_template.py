"""Unit tests for templates/antigravity-stop-verify/."""

from __future__ import annotations

import importlib.util
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_ROOT = REPO_ROOT / "templates" / "antigravity-stop-verify"
HOOKS_JSON = TEMPLATE_ROOT / ".agents" / "hooks.json"
SCRIPT_PATH = TEMPLATE_ROOT / ".agents" / "scripts" / "stop-verify.py"


def _load_stop_verify():
    spec = importlib.util.spec_from_file_location("stop_verify_template", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["stop_verify_template"] = mod
    spec.loader.exec_module(mod)
    return mod


stop_verify = _load_stop_verify()


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(repo_dir),
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=str(repo_dir),
        check=True,
        capture_output=True,
        text=True,
    )
    (repo_dir / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(repo_dir), check=True, capture_output=True, text=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=str(repo_dir),
        check=True,
        capture_output=True,
        text=True,
    )


def _run_hook_cli(
    stdin_text: str,
    *,
    env_overrides: dict[str, str] | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("SKIP_STOP_VERIFY", None)
    if env_overrides:
        env.update(env_overrides)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        input=stdin_text,
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr!r}"
    return json.loads(proc.stdout.strip())


class TestStopVerifyTemplateFiles(unittest.TestCase):
    def test_script_compiles_executable_and_hooks_json_valid(self) -> None:
        py_compile.compile(str(SCRIPT_PATH), doraise=True)
        self.assertTrue(os.access(SCRIPT_PATH, os.X_OK))

        data = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
        stop_list = data["verify-on-stop"]["Stop"]
        self.assertEqual(len(stop_list), 1)
        self.assertIn("./scripts/stop-verify.py", stop_list[0]["command"])


class TestStopVerifyGates(unittest.TestCase):
    def test_skip_env_bypasses_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_hook_cli(
                json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp}),
                env_overrides={"SKIP_STOP_VERIFY": "1"},
            )
            self.assertEqual(res, {"decision": "stop"})

    def test_non_no_tool_call_continuation_and_bad_stdin_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            (repo / ".agents").mkdir()
            (repo / ".agents" / "verify-cmds.json").write_text(
                json.dumps({"commands": [[sys.executable, "-c", "import sys; sys.exit(1)"]]}),
                encoding="utf-8",
            )

            self.assertEqual(
                _run_hook_cli(json.dumps({"terminationReason": "MAX_INVOCATIONS", "cwd": tmp})),
                {"decision": "stop"},
            )
            self.assertEqual(
                _run_hook_cli(
                    json.dumps(
                        {
                            "terminationReason": "NO_TOOL_CALL",
                            "continuationActive": True,
                            "cwd": tmp,
                        }
                    )
                ),
                {"decision": "stop"},
            )
            self.assertEqual(_run_hook_cli("{not-json"), {"decision": "stop"})
            self.assertEqual(_run_hook_cli("[]"), {"decision": "stop"})

    def test_clean_git_repo_skips_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            # Commit config so the worktree stays clean; failing command must NOT run.
            (repo / ".agents").mkdir()
            (repo / ".agents" / "verify-cmds.json").write_text(
                json.dumps({"commands": [[sys.executable, "-c", "import sys; sys.exit(1)"]]}),
                encoding="utf-8",
            )
            subprocess.run(["git", "add", ".agents"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "add cfg"], cwd=str(repo), check=True, capture_output=True)

            res = _run_hook_cli(json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp}))
            self.assertEqual(res, {"decision": "stop"})

    def test_dirty_git_repo_pass_fail_timeout_and_bad_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_git_repo(repo)
            (repo / ".agents").mkdir()
            cfg = repo / ".agents" / "verify-cmds.json"

            # Pass
            cfg.write_text(
                json.dumps({"commands": [[sys.executable, "-c", "print('ok')"]]}),
                encoding="utf-8",
            )
            self.assertEqual(
                _run_hook_cli(json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp})),
                {"decision": "stop"},
            )

            # Fail -> continue with error tail
            cfg.write_text(
                json.dumps(
                    {
                        "commands": [
                            [sys.executable, "-c", "import sys; print('line1'); sys.stderr.write('boom_err\\n'); sys.exit(2)"]
                        ]
                    }
                ),
                encoding="utf-8",
            )
            res_fail = _run_hook_cli(json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp}))
            self.assertEqual(res_fail["decision"], "continue")
            self.assertIn("exit 2", res_fail["reason"])
            self.assertIn("boom_err", res_fail["reason"])

            # Timeout -> continue with timeout message (no crash)
            cfg.write_text(
                json.dumps(
                    {
                        "commands": [[sys.executable, "-c", "import time; time.sleep(2.0)"]],
                        "timeout_sec": 0.2,
                        "total_budget_sec": 5.0,
                    }
                ),
                encoding="utf-8",
            )
            res_timeout = _run_hook_cli(json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp}))
            self.assertEqual(res_timeout["decision"], "continue")
            self.assertIn("timed out", res_timeout["reason"])

            # Malformed config -> fail open
            cfg.write_text("{broken json", encoding="utf-8")
            self.assertEqual(
                _run_hook_cli(json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp})),
                {"decision": "stop"},
            )

    def test_non_git_directory_behavior(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agents").mkdir()
            cfg = root / ".agents" / "verify-cmds.json"

            cfg.write_text(
                json.dumps({"commands": [[sys.executable, "-c", "import sys; sys.exit(1)"]]}),
                encoding="utf-8",
            )
            self.assertEqual(
                _run_hook_cli(json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp})),
                {"decision": "stop"},
            )

            cfg.write_text(
                json.dumps(
                    {
                        "commands": [[sys.executable, "-c", "print('non-git fail'); import sys; sys.exit(3)"]],
                        "require_git": False,
                        "run_when_clean": True,
                    }
                ),
                encoding="utf-8",
            )
            res = _run_hook_cli(json.dumps({"terminationReason": "NO_TOOL_CALL", "cwd": tmp}))
            self.assertEqual(res["decision"], "continue")
            self.assertIn("non-git fail", res["reason"])


class TestDetectCommands(unittest.TestCase):
    def test_detects_check_py_and_js_and_compiled_stacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. scripts/check.py
            check_dir = root / "pycheck"
            (check_dir / "scripts").mkdir(parents=True)
            (check_dir / "scripts" / "check.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            self.assertEqual(stop_verify.detect_commands(check_dir), [[sys.executable, "scripts/check.py"]])

            # 2. Vitest without --run -> appends -- --run
            vitest_dir = root / "vitest_plain"
            vitest_dir.mkdir()
            (vitest_dir / "package.json").write_text(
                json.dumps({"scripts": {"build": "vite build", "test": "vitest"}}),
                encoding="utf-8",
            )
            self.assertEqual(
                stop_verify.detect_commands(vitest_dir),
                [["npm", "run", "build"], ["npm", "test", "--", "--run"]],
            )

            # 3. vitest run -> does not duplicate --run
            vitest_run_dir = root / "vitest_run"
            vitest_run_dir.mkdir()
            (vitest_run_dir / "package.json").write_text(
                json.dumps({"scripts": {"test": "vitest run"}}),
                encoding="utf-8",
            )
            self.assertEqual(stop_verify.detect_commands(vitest_run_dir), [["npm", "test"]])

            # 4. Jest + pnpm-lock.yaml -> uses pnpm and does NOT inject --run
            jest_dir = root / "jest_pnpm"
            jest_dir.mkdir()
            (jest_dir / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
            (jest_dir / "package.json").write_text(
                json.dumps({"scripts": {"build": "tsc", "test": "jest"}}),
                encoding="utf-8",
            )
            self.assertEqual(
                stop_verify.detect_commands(jest_dir),
                [["pnpm", "run", "build"], ["pnpm", "test"]],
            )

            # 5. Cargo.toml
            rust_dir = root / "rust_proj"
            rust_dir.mkdir()
            (rust_dir / "Cargo.toml").write_text("[package]\nname = 'demo'\n", encoding="utf-8")
            self.assertEqual(stop_verify.detect_commands(rust_dir), [["cargo", "test", "--quiet"]])

            # 6. go.mod
            go_dir = root / "go_proj"
            go_dir.mkdir()
            (go_dir / "go.mod").write_text("module example.com/demo\n", encoding="utf-8")
            self.assertEqual(stop_verify.detect_commands(go_dir), [["go", "test", "./..."]])


if __name__ == "__main__":
    unittest.main()
