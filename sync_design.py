#!/usr/bin/env python3
"""Copy the shared Kytosyn design system into this product's build inputs.

The shared originals at /home/hermes/kytosyn-design-system are owned by the
Chief of Staff and must stay untouched. This script copies the files the
explorer build needs into ``templates/kytosyn/`` and records a manifest of
sha256 digests, so:

* ``python3 sync_design.py``             copy (or refresh) the files + manifest
* ``python3 sync_design.py --check``     copies match the manifest and, when the
                                         design system is present on this host,
                                         the originals are unchanged since sync
* ``python3 sync_design.py --verify-src`` the shared originals only (proves this
                                         product never wrote to them)

What gets copied:
    tokens.css, kytosyn-components.css, tokens.json -> templates/kytosyn/
    brand/fonts/*.woff2 and the font licence/source .txt files
                                                    -> templates/kytosyn/fonts/

The copies are build inputs, not served files: ``build.py`` inlines the
stylesheet into the single-file ``index.html`` (fonts become data: URIs) and
``.vercelignore`` keeps ``templates/`` out of the Vercel upload. Never edit a
copy by hand — re-run this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

DESIGN_SYSTEM = Path("/home/hermes/kytosyn-design-system")
HERE = Path(__file__).resolve().parent
DEST = HERE / "templates" / "kytosyn"
MANIFEST = DEST / "MANIFEST.json"

# src (relative to the design system) -> dst (relative to templates/kytosyn)
COPY_MAP = {
    "tokens.css": "tokens.css",
    "kytosyn-components.css": "kytosyn-components.css",
    "tokens.json": "tokens.json",
}

# Font files are fonts by extension; the design system's brand/fonts/ also holds
# build_subset.py and locale_coverage.py, which are design-system tools and must
# not be copied into a product tree. Only the WOFF2 subset (and the licence /
# source notes) is copied: the explorer embeds the WOFF2 subset as data: URIs,
# so the 2.1 MB of upstream TTF faces stay in the design system and are not
# carried in this repository.
FONT_GLOBS = (
    "brand/fonts/*.woff2",
    "brand/fonts/*.woff",
    "brand/fonts/*.txt",  # OFL.txt, FiraCode-OFL.txt, SOURCE.txt
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_files() -> list[Path]:
    files: list[Path] = []
    for rel in COPY_MAP:
        path = DESIGN_SYSTEM / rel
        if path.is_file():
            files.append(path)
        else:
            print(f"MISSING in the design system: {path}", file=sys.stderr)
    files.extend(sorted({p for glob in FONT_GLOBS for p in DESIGN_SYSTEM.glob(glob)}))
    return files


def _dest_for(src: Path) -> Path:
    rel = src.relative_to(DESIGN_SYSTEM).as_posix()
    if rel in COPY_MAP:
        return DEST / COPY_MAP[rel]
    if rel.startswith("brand/fonts/"):
        return DEST / "fonts" / src.name
    raise ValueError(f"no destination mapping for {rel}")


def _source_commit() -> str:
    proc = subprocess.run(
        ["git", "-C", str(DESIGN_SYSTEM), "rev-parse", "HEAD"],
        capture_output=True, text=True,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def sync() -> int:
    if not DESIGN_SYSTEM.is_dir():
        print(f"design system not found: {DESIGN_SYSTEM}", file=sys.stderr)
        return 2
    DEST.mkdir(parents=True, exist_ok=True)
    entries: dict[str, dict[str, str]] = {}
    for src in _source_files():
        dest = _dest_for(src)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        entries[dest.relative_to(DEST).as_posix()] = {
            "sha256": sha256(dest),
            "source": src.relative_to(DESIGN_SYSTEM).as_posix(),
            "source_sha256": sha256(src),
        }
        print(f"copied  {entries[dest.relative_to(DEST).as_posix()]['source']:<44} -> {dest.relative_to(HERE)}")

    tokens = json.loads((DEST / "tokens.json").read_text(encoding="utf-8"))
    manifest = {
        "design_system": str(DESIGN_SYSTEM),
        "design_system_commit": _source_commit(),
        "tokens_version": (tokens.get("meta") or {}).get("version", ""),
        "note": "Copied verbatim from the shared design system. Do not edit; re-run sync_design.py.",
        "files": dict(sorted(entries.items())),
        "product_owned": ["templates/explorer.css", "templates/explorer.html"],
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"\nwrote {MANIFEST.relative_to(HERE)} ({len(entries)} files, tokens {manifest['tokens_version']})")
    return 0


def check() -> int:
    if not MANIFEST.is_file():
        print("no manifest: run `python3 sync_design.py` first", file=sys.stderr)
        return 2
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    problems: list[str] = []
    for rel, entry in manifest["files"].items():
        dest = DEST / rel
        if not dest.is_file():
            problems.append(f"missing copy: {rel}")
            continue
        if sha256(dest) != entry["sha256"]:
            problems.append(f"edited copy (re-run sync_design.py, do not hand-edit): {rel}")
        src = DESIGN_SYSTEM / entry["source"]
        if DESIGN_SYSTEM.is_dir():
            if not src.is_file():
                problems.append(f"source removed from the design system: {entry['source']}")
            elif sha256(src) != entry["source_sha256"]:
                problems.append(f"source changed upstream, re-run sync_design.py: {entry['source']}")
    if problems:
        for problem in problems:
            print(f"DRIFT  {problem}", file=sys.stderr)
        return 1
    where = "shared originals unchanged since the last sync" if DESIGN_SYSTEM.is_dir() \
        else "design system not present on this host; copies checked only"
    print(f"ok: {len(manifest['files'])} design-system files match the manifest; {where}")
    return 0


def verify_src() -> int:
    """Prove the shared originals were never written to by this product."""
    if not MANIFEST.is_file():
        print("no manifest: run `python3 sync_design.py` first", file=sys.stderr)
        return 2
    if not DESIGN_SYSTEM.is_dir():
        print(f"design system not present on this host: {DESIGN_SYSTEM}", file=sys.stderr)
        return 2
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    bad = 0
    for entry in manifest["files"].values():
        src = DESIGN_SYSTEM / entry["source"]
        if not src.is_file():
            print(f"MISSING  {src}", file=sys.stderr)
            bad += 1
        elif sha256(src) != entry["source_sha256"]:
            print(f"CHANGED  {src}", file=sys.stderr)
            bad += 1
    total = len(manifest["files"])
    print(f"{'FAIL' if bad else 'ok'}: {total - bad}/{total} shared files identical to the digests recorded at sync time")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="verify copies (and originals when present)")
    parser.add_argument("--verify-src", action="store_true", help="verify the shared originals only")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.verify_src:
        return verify_src()
    return sync()


if __name__ == "__main__":
    raise SystemExit(main())
