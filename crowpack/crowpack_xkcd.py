#!/usr/bin/env python3
"""
crowpack_xkcd.py — On-demand xkcd API downloader & 400x300 1-bit Atkinson packer
for CrowPanel 4.2" E-Reader Picture Mode (/screensavers/xkcd_####.bin).

Zero-Pip: Python 3 stdlib (urllib, json) + apt python3-pil.
"""

import argparse
import datetime
import io
import json
import os
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from dither import EPD_H, EPD_W, adjust_image, atkinson_dither, fit_image, pack_ssd1683

USER_AGENT = "crowpack-xkcd/1.0 (CrowPanel offline e-reader companion)"
TIMEOUT_SEC = 15

TITLE_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _get_title_font(px: int = 13):
    for p in TITLE_FONT_CANDIDATES:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, px)
            except Exception:
                pass
    return ImageFont.load_default()


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
        return resp.read()


def fetch_comic_meta(num: int | None = None) -> dict | None:
    """Fetch xkcd JSON metadata. Returns None on 404 (e.g. comic #404)."""
    url = "https://xkcd.com/info.0.json" if num is None else f"https://xkcd.com/{num}/info.0.json"
    try:
        raw = _http_get(url)
        return json.loads(raw.decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _comic_year(num: int) -> int | None:
    if num == 404:
        num = 405
    meta = fetch_comic_meta(num)
    if not meta:
        return None
    try:
        return int(meta.get("year", 0))
    except (TypeError, ValueError):
        return None


def find_year_range(target_year: int, latest_num: int) -> tuple[int, int]:
    """
    Binary-search the exact [first_id, last_id] of xkcd comics published in target_year.
    Uses ~20 lightweight JSON calls total.
    """
    if target_year < 2006:
        target_year = 2006

    # Lower bound: first comic with year >= target_year
    lo, hi = 1, latest_num
    while lo < hi:
        mid = (lo + hi) // 2
        y = _comic_year(mid)
        if y is None or y < target_year:
            lo = mid + 1
        else:
            hi = mid
    first_id = lo

    # Upper bound: last comic with year <= target_year
    lo, hi = first_id, latest_num
    while lo < hi:
        mid = (lo + hi + 1) // 2
        y = _comic_year(mid)
        if y is None or y > target_year:
            hi = mid - 1
        else:
            lo = mid
    last_id = lo

    # Verify first_id actually matches target_year
    fy = _comic_year(first_id)
    if fy != target_year:
        return (0, 0)
    return (first_id, last_id)


def render_xkcd_to_epd(
    img: Image.Image,
    num: int,
    title: str,
    show_title: bool = True,
    contrast: float = 1.15,
) -> tuple[bytes, Image.Image]:
    """Render an xkcd comic into a crisp 400x300 1-bit Atkinson-dithered SSD1683 buffer."""
    header_h = 20 if show_title else 0
    body_h = EPD_H - header_h

    fitted = fit_image(img, mode="contain", width=EPD_W, height=body_h, bg=255)
    adj = adjust_image(fitted, contrast=contrast, brightness=1.0)
    bw_body = atkinson_dither(adj).convert("L")

    canvas = Image.new("L", (EPD_W, EPD_H), 255)
    if show_title:
        draw = ImageDraw.Draw(canvas)
        font = _get_title_font(13)
        label = f"#{num}: {title}"
        if len(label) > 54:
            label = label[:51] + "..."
        draw.text((6, 2), label, fill=0, font=font)
        draw.line([(0, header_h - 1), (EPD_W - 1, header_h - 1)], fill=0, width=1)
        canvas.paste(bw_body, (0, header_h))
    else:
        canvas.paste(bw_body, (0, 0))

    bw_final = canvas.point(lambda p: 255 if p >= 128 else 0, mode="1")
    return pack_ssd1683(bw_final), bw_final.convert("L")


def resolve_ids(
    preset: str,
    year: int | None = None,
    start_id: int | None = None,
    end_id: int | None = None,
) -> tuple[list[int], int]:
    """Resolve a preset/year/range into a list of comic IDs. Returns (ids, latest_num)."""
    latest = fetch_comic_meta(None)
    if not latest or "num" not in latest:
        raise RuntimeError("Failed to fetch latest xkcd metadata")
    latest_num = int(latest["num"])

    p = preset.lower()
    if p == "week":
        ids = list(range(max(1, latest_num - 2), latest_num + 1))
    elif p == "month":
        ids = list(range(max(1, latest_num - 11), latest_num + 1))
    elif p == "latest25":
        ids = list(range(max(1, latest_num - 24), latest_num + 1))
    elif p == "latest50":
        ids = list(range(max(1, latest_num - 49), latest_num + 1))
    elif p == "random10":
        pool = [i for i in range(1, latest_num + 1) if i != 404]
        ids = sorted(random.sample(pool, min(10, len(pool))))
    elif p == "random25":
        pool = [i for i in range(1, latest_num + 1) if i != 404]
        ids = sorted(random.sample(pool, min(25, len(pool))))
    elif p == "year":
        y = year or datetime.date.today().year
        a, b = find_year_range(y, latest_num)
        ids = list(range(a, b + 1)) if a > 0 and b >= a else []
    elif p == "range":
        a = max(1, min(latest_num, int(start_id or 1)))
        b = max(a, min(latest_num, int(end_id or a)))
        ids = list(range(a, b + 1))
    else:
        raise ValueError(f"Unknown preset: {preset}")

    return [i for i in ids if i != 404], latest_num


def download_xkcd_ids(
    ids: list[int],
    out_root: Path,
    show_title: bool = True,
    contrast: float = 1.15,
    skip_existing: bool = True,
    progress_cb=None,
    cancel_event=None,
) -> dict:
    """Download and pack a list of xkcd comic IDs into <out_root>/screensavers/xkcd_####.bin."""
    out_dir = Path(out_root) / "screensavers"
    out_dir.mkdir(parents=True, exist_ok=True)

    total = len(ids)
    packed = 0
    skipped = 0
    failed = 0

    for idx, num in enumerate(ids, start=1):
        if cancel_event is not None and cancel_event.is_set():
            if progress_cb:
                progress_cb(idx - 1, total, "Cancelled by operator.", None)
            break

        out_path = out_dir / f"xkcd_{num:04d}.bin"
        if skip_existing and out_path.is_file() and out_path.stat().st_size == 15000:
            skipped += 1
            if progress_cb:
                progress_cb(idx, total, f"[SKIP] #{num:04d} already on SD", None)
            continue

        try:
            meta = fetch_comic_meta(num)
            if not meta or not meta.get("img"):
                skipped += 1
                if progress_cb:
                    progress_cb(idx, total, f"[SKIP] #{num:04d} not found / no image", None)
                continue

            img_url = meta["img"]
            title = meta.get("safe_title") or meta.get("title") or f"xkcd {num}"
            raw_img = _http_get(img_url)
            with Image.open(io.BytesIO(raw_img)) as im:
                epd_bytes, preview_l = render_xkcd_to_epd(
                    im, num=num, title=title, show_title=show_title, contrast=contrast
                )
            out_path.write_bytes(epd_bytes)
            packed += 1
            if progress_cb:
                progress_cb(idx, total, f"[OK] #{num:04d} {title} -> {out_path.name}", preview_l)
        except Exception as exc:
            failed += 1
            if progress_cb:
                progress_cb(idx, total, f"[ERR] #{num:04d}: {exc}", None)

    return {"total": total, "packed": packed, "skipped": skipped, "failed": failed}


def main() -> int:
    ap = argparse.ArgumentParser(description="Download xkcd comics for CrowPanel Picture Mode")
    ap.add_argument(
        "--preset",
        choices=["week", "month", "latest25", "latest50", "random10", "random25", "year", "range"],
        default="week",
    )
    ap.add_argument("--year", type=int, default=None, help="Year for --preset year (2006..present)")
    ap.add_argument("--start", type=int, default=None, help="Start ID for --preset range")
    ap.add_argument("--end", type=int, default=None, help="End ID for --preset range")
    ap.add_argument("--out-root", required=True, help="MicroSD root directory")
    ap.add_argument("--no-title", action="store_true", help="Omit #num: Title header strip")
    ap.add_argument("--overwrite", action="store_true", help="Re-download existing files")
    args = ap.parse_args()

    ids, latest = resolve_ids(args.preset, year=args.year, start_id=args.start, end_id=args.end)
    print(f"Latest xkcd is #{latest}. Resolved {len(ids)} comic(s) for preset '{args.preset}'.")
    if not ids:
        return 1

    def cb(done, total, msg, _prev):
        print(f"({done}/{total}) {msg}")

    summary = download_xkcd_ids(
        ids,
        Path(args.out_root),
        show_title=not args.no_title,
        skip_existing=not args.overwrite,
        progress_cb=cb,
    )
    print(f"Done: {summary['packed']} packed, {summary['skipped']} skipped, {summary['failed']} failed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
