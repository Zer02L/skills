# Orchestrator Task Template (Antigravity Neon + Executor)

Place static context and scope boundaries at the top, and put the actionable task last so long-context recency focuses on the deliverable while implicit prefix cache stays intact.

## Prompt template

```markdown
# Context & files
Inspect only these sources first (avoid scanning build artifacts, vendor dirs, or lockfiles):
- `@[path/to/spec-or-design]`
- `@[path/to/key-files]`

# Scope
- **Edit only:** `[dirs/files]`
- **Do not touch:** `[deploy configs, unrelated modules, lockfiles]`
- **New dependencies:** `[none / only X]`

# Requirements & edge cases
1. [Concrete requirement 1]
2. [Concrete requirement 2]
3. [Key edge case / invariant that must hold]

# Verification
Run after edits: `[build && test command]`
- If a check fails, fix the root cause (never disable tests or add stub passes) and re-run until green.

# Task
Using the context and scope above, first write a brief plan (<= 20 lines) covering affected files and data contracts, then implement the fix and verify it with the check command. Report concisely: changed files, verification output, and remaining risks.
```

## Antigravity mode quick guide

| Task size | Mode | Why |
| --- | --- | --- |
| 1-2 files, quick fix, Q&A | **Neon (`Medium`)** | Minimal quota burn without over-engineering |
| Standard feature (2-4 files), audit | **Neon (`High`)** | Default daily mode |
| Multi-file feature (5+ files), refactor + tests | **`Orchestrator (Neon + Executor)`** | Neon plans and resolves complex failures; cheaper executor handles routine edits |
| Stuck root-cause bug or heavy architecture | **Neon (`Extra High`)** *(pinpoint only)* | Greatly expands output verbosity; switch back to `High` right after |
