#!/usr/bin/env python3
"""
font_baker.py — Pre-bake condensed TrueType fonts into compact 1-bit .bfnt packs
for the CrowPanel 4.2" ESP32-S3 E-Reader.

Zero-Pip: Uses Python stdlib + apt python3-pil (Pillow).
Format (BFNT v1):
  Header (12 bytes, little-endian):
    4s  magic ("BFNT")
    B   version (1)
    B   px_size
    B   line_height
    B   ascent
    H   first_cp (32)
    H   last_cp (126)
  Glyph Table ((last_cp - first_cp + 1) * 12 bytes, little-endian):
    I   offset (into bitmap blob)
    B   width
    B   height
    b   x_offset
    b   y_offset
    B   x_advance
    3x  padding
  Bitmap Blob:
    Row-major 1-bit per pixel, MSB-first, each row padded to (width + 7) // 8 bytes.
    Bit 1 = ink pixel, Bit 0 = background.
"""

import argparse
import os
import struct
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FIRST_CP = 32
LAST_CP = 126

DEFAULT_SIZES = [16, 20, 24, 28]

CANDIDATE_FONTS = {
    "sans": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    "serif": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerifCondensed.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ],
}


def find_font_path(family: str, override: str | None = None) -> str:
    if override and os.path.isfile(override):
        return override
    for path in CANDIDATE_FONTS.get(family, []):
        if os.path.isfile(path):
            return path
    raise FileNotFoundError(f"No TTF font found for family '{family}'")


def bake_font(ttf_path: str, px_size: int, out_path: Path, threshold: int = 128) -> dict:
    font = ImageFont.truetype(ttf_path, px_size)
    ascent, descent = font.getmetrics()
    line_height = max(px_size + 2, ascent + descent + 2)

    glyph_entries = []
    bitmap_blob = bytearray()

    for cp in range(FIRST_CP, LAST_CP + 1):
        ch = chr(cp)
        advance = int(round(font.getlength(ch)))
        if advance < 1:
            advance = max(3, px_size // 3)

        if cp == 32:
            glyph_entries.append((len(bitmap_blob), 0, 0, 0, 0, min(255, advance)))
            continue

        # Render onto an oversized grayscale canvas at (pad, pad) using top-left anchor
        pad = 8
        canvas_w = max(advance + pad * 3, px_size * 2)
        canvas_h = line_height + pad * 2
        img = Image.new("L", (canvas_w, canvas_h), 0)
        draw = ImageDraw.Draw(img)
        draw.text((pad, pad), ch, font=font, fill=255)

        # Apply threshold to crisp 1-bit mask
        bw = img.point(lambda p: 255 if p >= threshold else 0, mode="1")
        bbox = bw.getbbox()
        if not bbox:
            glyph_entries.append((len(bitmap_blob), 0, 0, 0, 0, min(255, advance)))
            continue

        left, top, right, bottom = bbox
        w = right - left
        h = bottom - top
        x_off = max(-128, min(127, left - pad))
        y_off = max(-128, min(127, top - pad))

        crop = bw.crop(bbox)
        row_bytes = (w + 7) // 8
        offset = len(bitmap_blob)

        pixels = crop.load()
        for y in range(h):
            for bx in range(row_bytes):
                byte_val = 0
                for bit in range(8):
                    x = bx * 8 + bit
                    if x < w and pixels[x, y]:
                        byte_val |= (0x80 >> bit)
                bitmap_blob.append(byte_val)

        glyph_entries.append((
            offset,
            min(255, w),
            min(255, h),
            x_off,
            y_off,
            min(255, advance),
        ))

    header = struct.pack(
        "<4sBBBBHH",
        b"BFNT",
        1,
        min(255, px_size),
        min(255, line_height),
        min(255, ascent),
        FIRST_CP,
        LAST_CP,
    )

    table = bytearray()
    for offset, w, h, x_off, y_off, adv in glyph_entries:
        table.extend(struct.pack("<IBBbbB3x", offset, w, h, x_off, y_off, adv))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(header)
        f.write(table)
        f.write(bitmap_blob)

    return {
        "file": str(out_path),
        "px_size": px_size,
        "line_height": line_height,
        "bytes": len(header) + len(table) + len(bitmap_blob),
        "glyphs": len(glyph_entries),
    }


def bake_all(out_dir: Path, sans_ttf: str | None = None, serif_ttf: str | None = None, sizes=None) -> list[dict]:
    sizes = sizes or DEFAULT_SIZES
    results = []
    for fam, override in (("sans", sans_ttf), ("serif", serif_ttf)):
        ttf = find_font_path(fam, override)
        for sz in sizes:
            res = bake_font(ttf, sz, out_dir / f"{fam}_{sz}.bfnt")
            res["family"] = fam
            res["source"] = ttf
            results.append(res)
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="Bake condensed TTF fonts into CrowPanel .bfnt packs")
    ap.add_argument("--out-dir", required=True, help="Output directory for .bfnt files")
    ap.add_argument("--sans-ttf", default=None, help="Override path for Sans Condensed TTF")
    ap.add_argument("--serif-ttf", default=None, help="Override path for Serif Condensed TTF")
    ap.add_argument("--sizes", default="16,20,24,28", help="Comma-separated pixel sizes")
    args = ap.parse_args()

    sizes = [int(x.strip()) for x in args.sizes.split(",") if x.strip()]
    results = bake_all(Path(args.out_dir), args.sans_ttf, args.serif_ttf, sizes)
    for r in results:
        print(f"BAKED {r['family']:5s} {r['px_size']:2d}px (lh={r['line_height']:2d}) -> {r['file']} ({r['bytes']} bytes) [{os.path.basename(r['source'])}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
