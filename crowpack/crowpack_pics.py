#!/usr/bin/env python3
"""
crowpack_pics.py — Batch-convert images (.jpg/.png/.webp/.bmp) into 15,000-byte
400x300 1-bit Atkinson-dithered raw bitmaps for CrowPanel manual Picture Mode:
  <out_root>/screensavers/<name>.bin

Zero-Pip: stdlib + apt python3-pil.
"""

import argparse
import os
import re
import sys
import unicodedata
from pathlib import Path
from PIL import Image

from dither import process_image_to_epd

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def slugify_pic(name: str, max_len: int = 36) -> str:
    clean = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", clean).strip("_").lower()
    return (clean[:max_len].strip("_") or "pic")


def pack_picture(
    src_file: Path,
    out_root: Path,
    mode: str = "cover",
    contrast: float = 1.0,
    brightness: float = 1.0,
    invert: bool = False,
) -> dict:
    src_file = Path(src_file)
    if src_file.suffix.lower() not in SUPPORTED_EXTS:
        return {"status": "skipped", "file": str(src_file), "message": "Unsupported image type"}

    out_dir = Path(out_root) / "screensavers"
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify_pic(src_file.stem)
    out_path = out_dir / f"{slug}.bin"

    try:
        with Image.open(src_file) as im:
            raw, _ = process_image_to_epd(
                im,
                mode=mode,
                contrast=contrast,
                brightness=brightness,
                invert=invert,
            )
        out_path.write_bytes(raw)
        return {
            "status": "ok",
            "file": str(src_file),
            "out_file": str(out_path),
            "bytes": len(raw),
            "message": f"Packed -> screensavers/{slug}.bin ({len(raw)} bytes)",
        }
    except Exception as exc:
        return {"status": "error", "file": str(src_file), "message": str(exc)}


def pack_folder(
    src_dir: Path,
    out_root: Path,
    mode: str = "cover",
    contrast: float = 1.0,
    brightness: float = 1.0,
    invert: bool = False,
) -> list[dict]:
    results = []
    for p in sorted(Path(src_dir).iterdir()):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            results.append(pack_picture(p, out_root, mode, contrast, brightness, invert))
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="Pack images for CrowPanel Picture Mode")
    ap.add_argument("inputs", nargs="+", help="Image files or directories")
    ap.add_argument("--out-root", required=True, help="MicroSD root directory (writes to <out_root>/screensavers/)")
    ap.add_argument("--mode", choices=["cover", "contain", "stretch"], default="cover")
    ap.add_argument("--contrast", type=float, default=1.0)
    ap.add_argument("--brightness", type=float, default=1.0)
    ap.add_argument("--invert", action="store_true")
    args = ap.parse_args()

    out_root = Path(args.out_root)
    exit_code = 0
    for inp in args.inputs:
        p = Path(inp)
        items = pack_folder(p, out_root, args.mode, args.contrast, args.brightness, args.invert) if p.is_dir() else [
            pack_picture(p, out_root, args.mode, args.contrast, args.brightness, args.invert)
        ]
        for res in items:
            print(f"[{res['status'].upper()}] {os.path.basename(res['file'])}: {res['message']}")
            if res["status"] == "error":
                exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
