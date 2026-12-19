#!/usr/bin/env python3
"""Generate the installer payload integrity manifest (relative path -> size + sha256)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(8 * 1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: make_payload_manifest.py <payload_dir> <output_json>", file=sys.stderr)
        return 2
    payload = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2]).resolve()
    if not payload.is_dir():
        print(f"payload dir not found: {payload}", file=sys.stderr)
        return 1
    files: dict[str, dict] = {}
    for path in sorted(payload.rglob("*")):
        if path.is_symlink():
            print(f"refusing symlink in payload: {path}", file=sys.stderr)
            return 1
        if not path.is_file():
            continue
        rel = path.relative_to(payload).as_posix()
        if rel.startswith("/") or ".." in rel.split("/") or ":" in rel or "\\" in rel:
            print(f"unsafe payload path: {rel}", file=sys.stderr)
            return 1
        files[rel] = {"size": path.stat().st_size, "sha256": sha256_file(path)}
    if not files:
        print("payload is empty", file=sys.stderr)
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"files": files}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"manifest: {len(files)} files, {sum(v['size'] for v in files.values())} bytes -> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
