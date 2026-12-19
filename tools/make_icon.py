#!/usr/bin/env python3
"""Rasterize app/assets/icon.png and icon.ico from a square PNG source.

Usage:
    python tools/make_icon.py <source.png> [out_dir]

out_dir defaults to app/assets in this repository. Requires Pillow.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image

ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main() -> int:
    parser = argparse.ArgumentParser(description="Build icon.png / icon.ico from a PNG source.")
    parser.add_argument("source", help="square RGBA PNG")
    parser.add_argument("out_dir", nargs="?",
                        default=str(Path(__file__).resolve().parent.parent / "app" / "assets"))
    args = parser.parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    img = Image.open(args.source).convert("RGBA")
    img.resize((256, 256), Image.LANCZOS).save(out_dir / "icon.png")
    img.save(out_dir / "icon.ico", format="ICO", sizes=ICO_SIZES)
    print("icon assets written:", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
