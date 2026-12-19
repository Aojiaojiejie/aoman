#!/usr/bin/env python3
"""Compute SHA-256 for the fixed model pack and print/write JSON.

Usage:
    python tools/hash_models.py <models_dir> [-o hashes.json]

<models_dir> is the directory that contains diffusion_models/, text_encoders/,
vae/ and loras/ (default: %LOCALAPPDATA%\\Aoman\\models\\tela).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

FILES = {
    "dit": "diffusion_models/minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors",
    "text": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    "video_vae": "vae/minimax_h3_video_vae_int8_convrot.safetensors",
    "audio_vae": "vae/minimax_h3_audio_vae_fp32.safetensors",
    "lora": "loras/dmad_minimax_h3_4step_full_critic_comfyui.safetensors",
}


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def default_models_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Aoman" / "models" / "tela"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("models_dir", nargs="?", default=str(default_models_dir()))
    parser.add_argument("-o", "--output", help="write JSON to this file instead of stdout only")
    args = parser.parse_args()
    root = Path(args.models_dir)
    if not root.is_dir():
        print(f"models dir not found: {root}", file=sys.stderr)
        return 1
    result = {}
    for key, rel in FILES.items():
        path = root / rel
        started = time.time()
        result[key] = {"size": path.stat().st_size, "sha256": digest(path),
                       "seconds": round(time.time() - started, 1)}
        print(json.dumps({key: result[key]}, ensure_ascii=False), flush=True)
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print("DONE", out, flush=True)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
