# Nix + Tauri build hygiene — probe notes

Verified on a Tauri v2 / Vue / pnpm / Nix flake project with `serenity` + `songbird`.

## Measured baseline and result

| Check | Before | After |
| --- | --- | --- |
| `nix flake metadata --json path:PROJECT` source size | 12 GiB | 159 MiB |
| Warm `make test` | ~3m57s | ~5.4 s |
| Debug target size | 9.0 GiB | 3.8 GiB |
| Cold dev rebuild after profile change | — | ~4m07s |
| Release binary | — | 23 MiB (`libdubcast_lib.so` 333 KiB) |
| `nix store gc` reclaimed | — | 58.7 GiB |

## Exact probes

```bash
# Source path and size of a path: flake (this materialises the copy)
nix flake metadata --json path:PROJECT | python3 -c 'import json,sys; print(json.load(sys.stdin)["path"])'
du -sh "$SOURCE_PATH"

# Real target directory with config applied. Needs --manifest-path from repo root.
cargo metadata --no-deps --format-version 1 --manifest-path src-tauri/Cargo.toml |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["target_directory"])'

# Reclaim unreachable flake snapshots
nix store gc
```

## Verified behaviour

- A plain `path:` flake copies every file under the project root, including `target/`, `node_modules/`, `dist/` and `.git`. Adding `.gitignore` did not change the copied size. Creating a Git repo and committing did not change it either.
- `nix flake metadata --json git+file:///abs/path` reports a `path` that may not exist on disk until the flake is actually evaluated; do not use it to measure size.
- `nix store gc --max-freed` is rejected by recent Nix; plain `nix store gc` works.
- `target-dir` in `.cargo/config.toml` resolves relative to the directory that contains `.cargo` (the project root for a root-level config), not relative to `.cargo` itself or to the manifest. A root-level config with `../project-target` lands beside the project root; resolving from `.cargo` itself gives the wrong path.
- `cargo metadata` prints `target_directory` with unresolved `..` segments; resolve before comparing containment.
- Changing `[profile.dev] debug` requires a one-time full rebuild. `cargo clean --profile dev` keeps the release artifacts.
- `strip = true`, `lto = "thin"`, `codegen-units = 1`, `opt-level = "s"` in `[profile.release]` built cleanly for a Tauri v2 Linux project. Release link took ~6 minutes cold.

## Tradeoffs

- `debug = 1` keeps line tables but drops most DWARF; debugging works, detailed variable inspection does not. Use `debug = 0` only if the project has no native debugging needs.
- `lto = "thin"` plus `codegen-units = 1` favours smaller/faster release binaries over link speed. Skip them if release CI time matters more than binary size.
- `node_modules/` inside the root contributes ~150 MiB to the flake copy. That is acceptable; Cargo `target/` is the multi-gigabyte item. Git-backed flakes can exclude it if the workflow allows.
- Moving `target/` outside the project keeps artifacts from being deleted by project-level cleanup, so document the sibling directory in the Makefile/README.

## Cleanup order when the disk is full

1. Move existing `target/` out (same filesystem rename is instant).
2. Write `.cargo/config.toml` and `.gitignore`.
3. Run `nix store gc` to drop old 12 GiB path-flake snapshots.
4. Only then run `cargo clean --profile dev` if a smaller debug tree is needed (this forces one cold rebuild).
