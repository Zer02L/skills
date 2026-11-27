#!/usr/bin/env python3
"""Apply the standard Nix+Tauri build layout. Stdlib only."""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

IGNORE = (
    "node_modules/",
    "dist/",
    "target/",
    "src-tauri/target/",
    "*.tsbuildinfo",
)
MAKEFILE = """NIX_DEV = nix develop path:. --command

.PHONY: shell dev build test clean

shell:
\tnix develop path:.

dev:
\t$(NIX_DEV) pnpm tauri dev

build:
\t$(NIX_DEV) pnpm tauri build

test:
\t$(NIX_DEV) cargo test --manifest-path src-tauri/Cargo.toml

clean:
\t$(NIX_DEV) cargo clean --manifest-path src-tauri/Cargo.toml
"""


def find_flake_root(root):
    for p in [root, *root.parents]:
        if (p / "flake.nix").is_file():
            return p
    return None


def find_manifest(root):
    for rel in ("src-tauri/Cargo.toml", "Cargo.toml", "rust/Cargo.toml"):
        p = root / rel
        if p.is_file():
            return p
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".", help="project root (default: cwd)")
    ap.add_argument("--target-dir", help="relative to project root, or absolute")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve()
    flake = find_flake_root(root)
    if not flake:
        print("ERROR: no flake.nix at or above PROJECT", file=sys.stderr)
        return 2
    manifest = find_manifest(flake)
    if not manifest:
        print("ERROR: no Cargo.toml found under the flake root", file=sys.stderr)
        return 2

    raw = args.target_dir or f"../{flake.name.lower()}-target"
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = (flake / target).resolve()
    else:
        target = target.resolve()
    if target == flake or target.is_relative_to(flake):
        print("ERROR: target dir must be outside the flake root", file=sys.stderr)
        return 2

    cfg = flake / ".cargo" / "config.toml"
    existing = ""
    if cfg.is_file():
        existing = cfg.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'^\s*target-dir\s*=\s*["\']([^"\']+)["\']', existing, re.M)
    if m and (cfg.parent.parent / m.group(1)).resolve() == target:
        print(f"Already applied: {cfg} points target-dir to {target}")
        return 0

    actions = []
    if target.exists() and any(target.iterdir()):
        print(f"ERROR: destination already exists and is not empty: {target}", file=sys.stderr)
        return 2

    sources = [p for p in (flake / "target", manifest.parent / "target")
               if p.is_dir() and any(p.iterdir())]
    move_from = None
    if len(sources) > 1:
        print("ERROR: multiple target dirs found; move them manually: " +
              ", ".join(str(p) for p in sources), file=sys.stderr)
        return 2
    if sources:
        move_from = sources[0]
        actions.append(f"move {move_from} -> {target}")

    if m:
        actions.append(f"keep existing target-dir in {cfg}")
    else:
        rel = os.path.relpath(target, cfg.parent.parent)
        actions.append(f"write {cfg} with target-dir = '{rel}'")

    gi = flake / ".gitignore"
    missing = []
    existing = gi.read_text(encoding="utf-8", errors="replace") if gi.is_file() else ""
    for entry in IGNORE:
        if not re.search(rf"^\s*{re.escape(entry)}\s*$", existing, re.M):
            missing.append(entry)
    if missing:
        actions.append(f"append to {gi}: {', '.join(missing)}")

    mk = flake / "Makefile"
    if not mk.is_file():
        actions.append(f"write {mk} with shell/dev/build/test/clean targets")

    print("Planned actions:")
    for a in actions:
        print(f"  - {a}")
    if not args.dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        if move_from:
            shutil.move(str(move_from), str(target))
        cfg.parent.mkdir(parents=True, exist_ok=True)
        if not m:
            rel = os.path.relpath(target, cfg.parent.parent)
            with cfg.open("a", encoding="utf-8") as f:
                f.write(f'\n[build]\ntarget-dir = "{rel}"\n')
        if missing:
            with gi.open("a", encoding="utf-8") as f:
                f.write("\n# Build outputs\n" + "\n".join(missing) + "\n")
        if not mk.is_file():
            mk.write_text(MAKEFILE, encoding="utf-8")
        print("Applied. Next: python3 scripts/check-build-hygiene.py --root PROJECT")
    return 0


if __name__ == "__main__":
    sys.exit(main())
