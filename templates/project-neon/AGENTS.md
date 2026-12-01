# Project Rules (Antigravity / Gemini 4 Neon)

> Keep this root file static and single-screen (~25-35 lines). Avoid dates, task IDs, or dynamic status lines at the top so implicit prompt caching stays warm.

## Output register

1. **Concise technical output.** Keep code, paths, commands, and errors exact and complete. Keep explanations brief and bulleted without filler or recapping obvious diffs. End each coding turn with: changed files, verification command run, and result.

## Working discipline

2. **Inspect before editing.** Read real files before making claims. If a symbol, path, or fact is missing from the repo, write `no data` and check with a tool (or ask 1-2 targeted questions before expensive work).
3. **Local style & tight scope.** Match the naming, structure, and comment density of adjacent files; edit only files inside the current task scope. Report unrelated bugs instead of fixing them silently.
4. **Simplicity (KISS).** Prefer the smallest direct working change; introduce a new abstraction or dependency only when direct code genuinely duplicates logic or fails a requirement.
5. **Mandatory verification.** Treat work as done only after running local build/test checks and reading the output. If a check cannot run, list what remains unverified.

## Safety boundaries

6. **Confirm irreversible actions.** Apply local edits, builds, and tests directly. Before `git push`, deploys, data deletion, or external writes, show the command/diff and wait for confirmation.

## Project profile (fill per repo)

- **Stack:** `[language, framework, test runner]`
- **Check command:** `[build && test command]`
- **Key invariant:** `[primary architectural or privacy constraint]`
