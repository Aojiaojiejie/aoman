#!/usr/bin/env python3
"""Fetch and verify build dependencies (ffmpeg 9.1 essentials and tela v0.5.21-cu134).

Reads manifests/ffmpeg91.json and manifests/tela.json, downloads archives with
progress and speed output, verifies SHA-256, extracts them into
<deps-dir>/ffmpeg and <deps-dir>/tela/<version>, and verifies the extracted
binaries. Files that already exist with the expected hash are skipped.

Usage:
    python scripts/fetch_deps.py [--deps-dir build/deps] [--only ffmpeg|tela]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app" / "backend"))
from version import TELA_EXE_SHA256, TELA_VERSION  # noqa: E402

# Hashes of the binaries produced by the pinned ffmpeg 9.1 essentials archive.
FFMPEG_SHA256 = "ed8f66cb877087a96f5bbb40a2944f0e764f2ad8870d5cb647360d912e62bc07"
FFPROBE_SHA256 = "df0199f606faa88e9ad192732a7c3987acfb647663534c297772e17730611a08"

CHUNK = 1024 * 1024
USER_AGENT = "aoman-fetch-deps/1.5"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _fmt_mb(num_bytes: float) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def download(urls: list[str], dest: Path, size: int, sha256: str) -> None:
    if dest.is_file() and dest.stat().st_size == size and sha256_file(dest) == sha256.lower():
        print(f"[cached] {dest.name} ({_fmt_mb(size)}) verified")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for url in urls:
        part = dest.with_name(dest.name + ".part")
        try:
            print(f"[download] {dest.name} <- {url}")
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as resp, part.open("wb") as out:
                total = int(resp.headers.get("Content-Length") or size)
                done = 0
                started = time.time()
                last_print = 0.0
                while True:
                    block = resp.read(CHUNK)
                    if not block:
                        break
                    out.write(block)
                    done += len(block)
                    now = time.time()
                    if now - last_print >= 0.5 or done >= total:
                        last_print = now
                        elapsed = max(now - started, 0.001)
                        speed = done / elapsed
                        pct = 100.0 * done / total if total else 0.0
                        eta = (total - done) / speed if speed > 0 else 0.0
                        print(f"\r  {pct:5.1f}%  {_fmt_mb(done)} / {_fmt_mb(total)}  "
                              f"{speed / (1024 * 1024):5.2f} MB/s  ETA {eta:5.0f}s", end="", flush=True)
                print()
            if part.stat().st_size != size:
                raise ValueError(f"size mismatch: got {part.stat().st_size}, expected {size}")
            actual = sha256_file(part)
            if actual != sha256.lower():
                raise ValueError(f"sha256 mismatch: got {actual}, expected {sha256}")
            os.replace(part, dest)
            print(f"[ok] {dest.name} verified ({_fmt_mb(size)}, sha256 {actual[:16]}...)")
            return
        except Exception as exc:  # try the next mirror
            errors.append(f"{url}: {exc}")
            print(f"\n[warn] download failed: {exc}")
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
    raise SystemExit("all mirrors failed:\n  " + "\n  ".join(errors))


def find_7z() -> str:
    hint = os.environ.get("AOMAN_7Z", "")
    if hint and Path(hint).is_file():
        return hint
    for name in ("7z", "7zz", "7za"):
        found = shutil.which(name)
        if found:
            return found
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "7-Zip" / "7z.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "7-Zip" / "7z.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    raise SystemExit("7-Zip not found: install 7-Zip, add 7z.exe to PATH, or set AOMAN_7Z")


def extract_ffmpeg(archive: Path, deps_dir: Path) -> None:
    seven = find_7z()
    target = deps_dir / "ffmpeg"
    with tempfile.TemporaryDirectory(prefix="aoman-ffmpeg-") as tmp:
        result = subprocess.run([seven, "x", str(archive), f"-o{tmp}", "-y"],
                                capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            raise SystemExit(f"7z extraction failed ({result.returncode}): {result.stderr or result.stdout}")
        tmp_path = Path(tmp)
        exes = {p.name.lower(): p for p in tmp_path.rglob("*.exe")}
        for name, expected in (("ffmpeg.exe", FFMPEG_SHA256), ("ffprobe.exe", FFPROBE_SHA256)):
            src = exes.get(name)
            if src is None:
                raise SystemExit(f"{name} not found inside {archive.name}")
            actual = sha256_file(src)
            if actual != expected:
                raise SystemExit(f"{name} sha256 mismatch: got {actual}, expected {expected}")
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target / name)
            print(f"[ok] {target / name} verified ({_fmt_mb((target / name).stat().st_size)})")


def extract_tela(archive: Path, deps_dir: Path) -> None:
    target = deps_dir / "tela" / TELA_VERSION
    tmp = deps_dir / "tela" / (".extract-" + TELA_VERSION)
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/") or ":" in name:
                raise SystemExit(f"unsafe path in {archive.name}: {info.filename}")
        zf.extractall(tmp)
    exe = tmp / "bin" / "tela.exe"
    if not exe.is_file():
        raise SystemExit(f"bin/tela.exe not found inside {archive.name}")
    actual = sha256_file(exe)
    if actual != TELA_EXE_SHA256:
        raise SystemExit(f"tela.exe sha256 mismatch: got {actual}, expected {TELA_EXE_SHA256}")
    for required in ("LICENSE", "THIRD_PARTY_NOTICES.txt"):
        if not (tmp / required).is_file():
            raise SystemExit(f"{required} missing from {archive.name}")
    size_bytes = exe.stat().st_size
    if target.exists():
        shutil.rmtree(target)
    os.replace(tmp, target)
    print(f"[ok] {target / 'bin' / 'tela.exe'} verified ({_fmt_mb(size_bytes)})")


def fetch_ffmpeg(deps_dir: Path) -> None:
    target = deps_dir / "ffmpeg"
    if all((target / name).is_file() and sha256_file(target / name) == digest
           for name, digest in (("ffmpeg.exe", FFMPEG_SHA256), ("ffprobe.exe", FFPROBE_SHA256))):
        print(f"[cached] ffmpeg / ffprobe verified in {target}")
        return
    manifest = json.loads((ROOT / "manifests" / "ffmpeg91.json").read_text(encoding="utf-8"))
    entry = manifest["files"][0]
    archive = deps_dir / "downloads" / Path(entry["dest"]).name
    download(entry["urls"], archive, int(entry["size"]), entry["sha256"])
    extract_ffmpeg(archive, deps_dir)


def fetch_tela(deps_dir: Path) -> None:
    exe = deps_dir / "tela" / TELA_VERSION / "bin" / "tela.exe"
    if exe.is_file() and sha256_file(exe) == TELA_EXE_SHA256:
        print(f"[cached] tela {TELA_VERSION} verified in {exe.parent.parent}")
        return
    manifest = json.loads((ROOT / "manifests" / "tela.json").read_text(encoding="utf-8"))
    entry = manifest["files"][0]
    archive = deps_dir / "downloads" / Path(entry["dest"]).name
    download(entry["urls"], archive, int(entry["size"]), entry["sha256"])
    extract_tela(archive, deps_dir)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch and verify build dependencies.")
    parser.add_argument("--deps-dir", default=str(ROOT / "build" / "deps"),
                        help="where ffmpeg/ and tela/ are placed (default: build/deps)")
    parser.add_argument("--only", choices=("ffmpeg", "tela"), help="fetch a single dependency")
    args = parser.parse_args()
    deps_dir = Path(args.deps_dir).resolve()
    print(f"deps dir: {deps_dir}")
    if args.only in (None, "ffmpeg"):
        fetch_ffmpeg(deps_dir)
    if args.only in (None, "tela"):
        fetch_tela(deps_dir)
    print("dependencies ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
