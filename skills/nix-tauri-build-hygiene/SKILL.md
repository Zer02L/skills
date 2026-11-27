---
name: nix-tauri-build-hygiene
description: Keep Nix-based Tauri/Rust builds fast and small. Use when a path: flake copies target/ or node_modules/ into /nix/store, nix develop takes minutes, disk fills during cargo or tauri builds, or when asked to optimize a Nix Tauri build. Covers target-dir placement, flake source size checks, disk headroom, Cargo profiles and cleanup. Not for pure Vite/web builds, non-Nix CI, or runtime performance tuning.
---

# Nix + Tauri build hygiene

## Why this exists

A `path:` flake copies **every file under the project root** into `/nix/store`. Cargo's `target/` changes on every build, so the source hash changes and gigabytes get re-copied before compilation even starts. A real Tauri project measured 12 GB of flake source; moving `target/` outside the root brought it to 159 MB and a warm dev command from ~4 min to ~5 s. Verified: `.gitignore` and `git init` do **not** shrink a plain `path:` flake.

## When to use

- `nix develop path:.`, `pnpm tauri dev`, or `pnpm tauri build` is slow or the disk fills.
- A flake source contains `target/`, `node_modules/`, or other build caches.
- Asked to optimize or speed up a Nix-based Tauri/Rust build.

Skip: Vite-only frontend work, plain `cargo` without Nix, Docker CI, runtime performance.

## Primary path

1. **Measure first** (no writes):
   `python3 scripts/check-build-hygiene.py --root PROJECT`
   Reports flake source bytes, target dir location, free disk, and profile red flags. Use `--no-nix` in offline environments.
2. **Apply the standard layout** only if the check reports the target inside the flake root:
   `python3 scripts/apply-build-hygiene.py --root PROJECT --dry-run`, then without `--dry-run`.
   It writes `.cargo/config.toml` with `target-dir` outside the root, moves an existing `target/`, appends `.gitignore` entries, and adds a small Makefile if absent. It never overwrites an existing `target-dir` setting or merges into an existing destination.
3. **Set Cargo profiles** in the Rust manifest (only when absent or full-debug):

   ```toml
   [profile.dev]
   debug = 1            # line tables, not full DWARF
   incremental = true

   [profile.release]
   opt-level = "s"
   lto = "thin"
   codegen-units = 1
   strip = true
   ```

4. **Verify and re-measure**: `make test` (or `nix develop path:. --command cargo test --manifest-path src-tauri/Cargo.toml`), then run the check script again.
5. **Reclaim space** if the disk is already full: `nix store gc`. Recent Nix rejects `--max-freed`; don't suggest it.

## Hard pitfalls

- `target-dir` paths resolve **relative to the directory containing `.cargo`** (the project root for a root-level config), not relative to `.cargo` itself or the manifest. From a root-level config, `../<name>-target` means a sibling of the project root.
- `cargo metadata` from the repo root needs `--manifest-path src-tauri/Cargo.toml`; its `target_directory` may contain `..`, so resolve it before path comparisons.
- Changing `[profile.dev] debug` forces one cold rebuild. Do `cargo clean --profile dev` once, then measure; don't interpret that first slow build as a regression.
- Git-backed `git+file:` flakes can report a store path in metadata that is not materialized until evaluation; measure source size from a `path:` flake instead.
- Keep `node_modules/` in place unless the flake is Git-backed; ~150 MB is fine. Cargo `target/` is the multi-gigabyte item to move.

## Minimal result to aim for

```toml
# .cargo/config.toml
[build]
target-dir = "../project-target"
```

```make
NIX_DEV = nix develop path:. --command
test:
	$(NIX_DEV) cargo test --manifest-path src-tauri/Cargo.toml
```

Longer probe notes, exact measured numbers and cleanup commands: `references/nix-tauri-notes.md`.
