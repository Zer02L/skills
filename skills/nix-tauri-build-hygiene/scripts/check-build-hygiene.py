#!/usr/bin/env python3
"""Report Nix+Tauri build hygiene. Stdlib only, no writes."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def run(cmd, timeout=30):
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def dir_bytes(path):
    out = run(["du", "-sb", str(path)], timeout=60)
    try:
        return int(out.split()[0])
    except (ValueError, IndexError):
        return None


def human(n):
    if n is None:
        return "unknown"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or unit == "TiB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return str(n)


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


def config_target(root):
    cfg = root / ".cargo" / "config.toml"
    if not cfg.is_file():
        return None, None
    text = cfg.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'^\s*target-dir\s*=\s*["\']([^"\']+)["\']', text, re.M)
    if not m:
        return None, cfg
    # Cargo resolves config paths from the directory that contains .cargo,
    # not from .cargo itself.
    base = cfg.parent.parent
    return (base / m.group(1)).resolve(), cfg


def metadata_target(manifest):
    if not shutil.which("cargo"):
        return None
    out = run(
        [
            "cargo", "metadata", "--no-deps", "--format-version", "1",
            "--manifest-path", str(manifest),
        ],
        timeout=60,
    )
    if not out:
        return None
    try:
        return Path(json.loads(out)["target_directory"]).resolve()
    except (ValueError, KeyError):
        return None


def profile_flags(manifest):
    if not manifest:
        return []
    text = manifest.read_text(encoding="utf-8", errors="replace")
    flags = []
    dev = re.search(r"\[profile\.dev\]\s*([^\[]*)", text)
    if dev and not re.search(r"^\s*debug\s*=\s*[01]\s*$", dev.group(1), re.M):
        flags.append("dev profile has no `debug = 0/1` (full DWARF inflates target/)")
    rel = re.search(r"\[profile\.release\]\s*([^\[]*)", text)
    if rel:
        for key in ("strip", "lto", "opt-level"):
            if not re.search(rf"^\s*{re.escape(key)}\s*=", rel.group(1), re.M):
                flags.append(f"release profile has no `{key}`")
    return flags


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".", help="project root (default: cwd)")
    ap.add_argument("--no-nix", action="store_true", help="skip flake source measurement")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve()
    flake = find_flake_root(root)
    manifest = find_manifest(root) if flake else None
    target, cfg = config_target(flake or root)
    if target is None and manifest:
        target = metadata_target(manifest)

    inside = bool(flake and target and target.is_relative_to(flake))
    leftover = []
    if flake:
        for cand in (flake / "target", flake / "src-tauri" / "target"):
            size = dir_bytes(cand) if cand.is_dir() else None
            if size:
                leftover.append((str(cand), size))

    free = shutil.disk_usage(flake or root).free
    source_path, source_size = None, None
    if flake and not args.no_nix and shutil.which("nix"):
        meta = run(
            ["nix", "flake", "metadata", "--json", f"path:{flake}"], timeout=180
        )
        if meta:
            try:
                source_path = json.loads(meta).get("path")
            except ValueError:
                source_path = None
            if source_path:
                source_size = dir_bytes(Path(source_path))

    problems = []
    if flake is None:
        problems.append("no flake.nix found at or above PROJECT")
    if inside:
        problems.append(f"Cargo target dir is inside the flake root: {target}")
    if leftover:
        problems.append("build artifacts remain inside the flake root: " +
                        ", ".join(f"{p} ({human(s)})" for p, s in leftover))
    if free < 5 * 1024**3:
        problems.append(f"less than 5 GiB free: {human(free)}")
    if source_size is not None and source_size > 1024**3:
        problems.append(f"flake source is {human(source_size)} (should be well under 1 GiB)")
    if cfg is None and manifest:
        problems.append("no .cargo/config.toml with target-dir outside the flake root")
    problems.extend(profile_flags(manifest))

    result = {
        "flake_root": str(flake) if flake else None,
        "manifest": str(manifest) if manifest else None,
        "target_dir": str(target) if target else None,
        "target_inside_flake": inside,
        "leftover_artifacts": [{"path": p, "bytes": s} for p, s in leftover],
        "free_bytes": free,
        "flake_source_path": source_path,
        "flake_source_bytes": source_size,
        "problems": problems,
        "ok": not problems,
    }
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"flake root : {result['flake_root']}")
        print(f"target dir : {result['target_dir']} (inside={inside})")
        print(f"free disk  : {human(free)}")
        print(f"flake src  : {human(source_size)}" +
              (f"  {source_path}" if source_path else ""))
        if problems:
            print("PROBLEMS:")
            for p in problems:
                print(f"  - {p}")
        else:
            print("OK: build layout is clean")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
