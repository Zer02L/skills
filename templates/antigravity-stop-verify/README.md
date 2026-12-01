# Antigravity `Stop` Verification Hook Template

Drop-in `.agents/hooks.json` + `.agents/scripts/stop-verify.py` gate that verifies builds and tests once at turn completion (`Stop`), only when the workspace actually has uncommitted changes.

## Install into a project

1. Copy `.agents/` into the root of your target repository:
   ```bash
   cp -r templates/antigravity-stop-verify/.agents /path/to/your-project/
   chmod +x /path/to/your-project/.agents/scripts/stop-verify.py
   ```
2. Optional: create `.agents/verify-cmds.json` in your target repository to override auto-detected commands, timeouts, or git gating:
   ```json
   {
     "commands": [
       ["npm", "run", "build"],
       "npx vitest run"
     ],
     "timeout_sec": 35,
     "total_budget_sec": 75,
     "require_git": true,
     "run_when_clean": false
   }
   ```

## Behavior & escape hatch

- Runs only when `terminationReason == "NO_TOOL_CALL"` and `continuationActive` is false (at most one retry per turn).
- Skips cleanly on clean git worktrees (`git status --porcelain` empty) or non-git folders by default, so Q&A/planning turns do not block.
- Auto-detects `scripts/check.py`, JS lockfile managers (`pnpm`/`yarn`/`bun`/`npm` with `CI=1`, adding `-- --run` only for Vitest), `Cargo.toml`, `go.mod`, or `pytest`.
- Bypass temporarily with `SKIP_STOP_VERIFY=1`.
