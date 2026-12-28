#!/usr/bin/env python3
"""
crowpack_books.py — Pack .epub, .pdf, or .txt into CrowPanel microSD format:
  <out_root>/books/<slug>/book.bin    (reflowable ASCII-clean UTF-8 + <<IMG:img_###.bin>>)
  <out_root>/books/<slug>/img_###.bin (15,000-byte 400x300 1-bit Atkinson-dithered bitmaps)
  <out_root>/books/<slug>/title.txt   (display title for on-device Library menu)

Zero-Pip: stdlib + apt python3-pil + poppler-utils (pdftotext, pdfimages).
"""

import argparse
import html
import io
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from PIL import Image

from dither import process_image_to_epd

MIN_IMG_DIM = 64  # Skip tiny icons / bullets / decorative rules
IMG_MARKER_FMT = "<<IMG:{name}>>"

TYPO_MAP = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": ",",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u2013": "-",
    "\u2014": "--",
    "\u2015": "--",
    "\u2026": "...",
    "\u00a0": " ",
    "\u2002": " ",
    "\u2003": " ",
    "\u2009": " ",
    "\u200b": "",
    "\ufeff": "",
    "\u00ad": "",
    "\u2022": "*",
    "\u00b7": "*",
})


def slugify(name: str, max_len: int = 40) -> str:
    clean = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", clean).strip("_").lower()
    return (clean[:max_len].strip("_") or "book")


def normalize_text(text: str) -> str:
    text = text.translate(TYPO_MAP)
    text = unicodedata.normalize("NFKD", text)
    out = []
    for ch in text:
        code = ord(ch)
        if ch == "\n" or (32 <= code <= 126):
            out.append(ch)
        elif ch in ("\t", "\r"):
            out.append(" ")
    return "".join(out)


def clean_paragraph(text: str) -> str:
    text = normalize_text(text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    return text


def is_usable_image(img: Image.Image) -> bool:
    w, h = img.size
    if w < MIN_IMG_DIM or h < MIN_IMG_DIM:
        return False
    # Reject flat solid-color masks / blank images
    extrema = img.convert("L").getextrema()
    if extrema and (extrema[1] - extrema[0]) < 16:
        return False
    return True


class _XHTMLStreamParser(HTMLParser):
    """Extracts ordered text paragraphs and inline image src references from EPUB XHTML."""

    BLOCK_TAGS = {
        "p", "div", "h1", "h2", "h3", "h4", "h5", "h6",
        "li", "blockquote", "pre", "section", "article", "tr", "dt", "dd",
    }
    SKIP_TAGS = {"script", "style", "head", "title", "nav"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events: list[tuple[str, str]] = []  # ("text", paragraph) | ("img", src)
        self._buf: list[str] = []
        self._skip_depth = 0

    def _flush(self):
        if not self._buf:
            return
        para = clean_paragraph("".join(self._buf))
        self._buf.clear()
        if para:
            self.events.append(("text", para))

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower().split(":")[-1]
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        if t in self.BLOCK_TAGS:
            self._flush()
        elif t == "br":
            self._buf.append(" ")
        elif t in ("img", "image"):
            attr_map = {k.lower().split(":")[-1]: v for k, v in attrs if v}
            src = attr_map.get("src") or attr_map.get("href")
            if src:
                self._flush()
                self.events.append(("img", src))

    def handle_endtag(self, tag: str):
        t = tag.lower().split(":")[-1]
        if t in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str):
        if self._skip_depth > 0:
            return
        if data:
            self._buf.append(data)

    def finalize(self) -> list[tuple[str, str]]:
        self._flush()
        return self.events


def _extract_epub(src_path: Path, book_dir: Path) -> tuple[str, list[str], int]:
    title = src_path.stem
    blocks: list[str] = []
    img_count = 0

    with zipfile.ZipFile(src_path, "r") as zf:
        names = set(zf.namelist())
        opf_path = None
        if "META-INF/container.xml" in names:
            root = ET.fromstring(zf.read("META-INF/container.xml"))
            for elem in root.iter():
                if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                    opf_path = elem.attrib["full-path"]
                    break

        spine_files: list[str] = []
        if opf_path and opf_path in names:
            opf_dir = posixpath.dirname(opf_path)
            opf_root = ET.fromstring(zf.read(opf_path))

            # Extract title
            for elem in opf_root.iter():
                if elem.tag.endswith("title") and elem.text and elem.text.strip():
                    title = clean_paragraph(elem.text) or title
                    break

            manifest: dict[str, str] = {}
            for elem in opf_root.iter():
                if elem.tag.endswith("item"):
                    iid = elem.attrib.get("id")
                    href = elem.attrib.get("href")
                    if iid and href:
                        resolved = posixpath.normpath(posixpath.join(opf_dir, href))
                        manifest[iid] = resolved

            for elem in opf_root.iter():
                if elem.tag.endswith("itemref"):
                    idref = elem.attrib.get("idref")
                    if idref in manifest:
                        spine_files.append(manifest[idref])

        if not spine_files:
            spine_files = sorted(
                n for n in names if n.lower().endswith((".xhtml", ".html", ".htm"))
            )

        seen_imgs: dict[str, str] = {}
        for xhtml_path in spine_files:
            if xhtml_path not in names:
                continue
            raw_html = zf.read(xhtml_path).decode("utf-8", errors="replace")
            parser = _XHTMLStreamParser()
            parser.feed(raw_html)
            events = parser.finalize()
            base_dir = posixpath.dirname(xhtml_path)

            for kind, val in events:
                if kind == "text":
                    blocks.append(val)
                elif kind == "img":
                    clean_src = html.unescape(val.split("#")[0].split("?")[0])
                    resolved = posixpath.normpath(posixpath.join(base_dir, clean_src))
                    if resolved not in names:
                        continue
                    if resolved in seen_imgs:
                        blocks.append(IMG_MARKER_FMT.format(name=seen_imgs[resolved]))
                        continue
                    try:
                        img_bytes = zf.read(resolved)
                        with Image.open(io.BytesIO(img_bytes)) as im:
                            if not is_usable_image(im):
                                continue
                            epd_raw, _ = process_image_to_epd(im, mode="contain", contrast=1.1)
                        img_count += 1
                        fname = f"img_{img_count:03d}.bin"
                        (book_dir / fname).write_bytes(epd_raw)
                        seen_imgs[resolved] = fname
                        blocks.append(IMG_MARKER_FMT.format(name=fname))
                    except Exception:
                        continue

    return title, blocks, img_count


def _reflow_pdf_pages(pages: list[str]) -> list[list[str]]:
    """
    Deterministic PDF paragraph reflow:
    - Strips repeated running headers/footers across pages
    - Strips standalone page numbers
    - De-hyphenates line-end splits and joins hard-wrapped mid-sentence lines
    Returns list of paragraph lists (one list per page so page-aligned images can be interleaved).
    """
    page_lines: list[list[str]] = []
    edge_counter: Counter[str] = Counter()

    for p in pages:
        lines = [line.rstrip() for line in p.splitlines()]
        # Trim leading/trailing empty lines
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        page_lines.append(lines)
        if len(pages) >= 4 and lines:
            top = re.sub(r"\d+", "#", lines[0].strip())
            bot = re.sub(r"\d+", "#", lines[-1].strip())
            if top:
                edge_counter[top] += 1
            if bot and bot != top:
                edge_counter[bot] += 1

    repeated_edges = {
        k for k, v in edge_counter.items()
        if len(pages) >= 4 and (v / len(pages)) >= 0.4
    }

    page_num_re = re.compile(r"^\s*(?:page\s+)?\d+(?:\s*(?:/|of)\s*\d+)?\s*$", re.I)

    out_pages: list[list[str]] = []
    for lines in page_lines:
        filtered: list[str] = []
        for idx, line in enumerate(lines):
            s = line.strip()
            if idx in (0, len(lines) - 1) and s:
                norm = re.sub(r"\d+", "#", s)
                if norm in repeated_edges:
                    continue
            if s and page_num_re.match(s):
                continue
            filtered.append(line)

        paras: list[str] = []
        cur: list[str] = []

        def flush_cur():
            if not cur:
                return
            joined = ""
            for part in cur:
                if not joined:
                    joined = part
                elif joined.endswith("-") and len(joined) >= 2 and joined[-2].isalpha() and part and part[0].islower():
                    joined = joined[:-1] + part
                else:
                    joined = joined + " " + part
            p_clean = clean_paragraph(joined)
            if p_clean:
                paras.append(p_clean)
            cur.clear()

        for line in filtered:
            s = line.strip()
            if not s:
                flush_cur()
                continue
            # Treat short ALL-CAPS or clear heading / list item / indented new paragraph as break
            is_new_para = (
                bool(cur)
                and (
                    line.startswith("    ")
                    or s.startswith(("- ", "* ", "• "))
                    or (len(cur[-1]) < 48 and cur[-1][-1:] in ".!?:;\"'")
                )
            )
            if is_new_para:
                flush_cur()
            cur.append(s)

        flush_cur()
        out_pages.append(paras)

    return out_pages


def _extract_pdf(src_path: Path, book_dir: Path) -> tuple[str, list[str], int, str | None]:
    title = src_path.stem
    # Check pdftotext availability
    proc = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(src_path), "-"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return title, [], 0, f"pdftotext failed: {proc.stderr.strip()}"

    raw_text = proc.stdout
    pages = raw_text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()

    total_chars = sum(len(re.sub(r"\s+", "", p)) for p in pages)
    if total_chars < 50 or (len(pages) >= 3 and (total_chars / max(1, len(pages))) < 12):
        return title, [], 0, "No text layer - OCR required"

    # Extract embedded images mapped to page numbers via pdfimages -list + -png
    page_images: dict[int, list[str]] = {}
    img_count = 0
    with tempfile.TemporaryDirectory(prefix="crowpdf_") as td:
        td_path = Path(td)
        list_proc = subprocess.run(
            ["pdfimages", "-list", str(src_path)],
            capture_output=True,
            text=True,
        )
        img_pages: list[int] = []
        if list_proc.returncode == 0:
            for line in list_proc.stdout.splitlines()[2:]:
                parts = line.split()
                if len(parts) >= 3 and parts[0].isdigit():
                    img_pages.append(int(parts[0]))

        ext_proc = subprocess.run(
            ["pdfimages", "-png", str(src_path), str(td_path / "img")],
            capture_output=True,
            text=True,
        )
        if ext_proc.returncode == 0:
            extracted = sorted(td_path.glob("img-*.png"))
            for idx, png_path in enumerate(extracted):
                try:
                    with Image.open(png_path) as im:
                        if not is_usable_image(im):
                            continue
                        epd_raw, _ = process_image_to_epd(im, mode="contain", contrast=1.1)
                    img_count += 1
                    fname = f"img_{img_count:03d}.bin"
                    (book_dir / fname).write_bytes(epd_raw)
                    pno = img_pages[idx] if idx < len(img_pages) else len(pages)
                    page_images.setdefault(pno, []).append(fname)
                except Exception:
                    continue

    reflowed = _reflow_pdf_pages(pages)
    blocks: list[str] = []
    for p_idx, paras in enumerate(reflowed, start=1):
        blocks.extend(paras)
        for fname in page_images.get(p_idx, []):
            blocks.append(IMG_MARKER_FMT.format(name=fname))

    return title, blocks, img_count, None


def _extract_txt(src_path: Path) -> tuple[str, list[str]]:
    title = src_path.stem
    try:
        raw = src_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = src_path.read_text(encoding="latin-1", errors="replace")

    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    paras = []
    for chunk in re.split(r"\n\s*\n+", raw):
        joined = " ".join(line.strip() for line in chunk.splitlines() if line.strip())
        p = clean_paragraph(joined)
        if p:
            paras.append(p)
    return title, paras


def pack_book(src_file: Path, out_root: Path) -> dict:
    """
    Pack a single .epub, .pdf, or .txt into <out_root>/books/<slug>/.
    Returns status dict: {status: 'ok'|'skipped'|'error', slug, title, paragraphs, images, message, out_dir}
    """
    src_file = Path(src_file)
    ext = src_file.suffix.lower()
    if ext not in (".epub", ".pdf", ".txt"):
        return {
            "status": "skipped",
            "file": str(src_file),
            "message": f"Unsupported extension: {ext}",
        }

    slug = slugify(src_file.stem)
    books_root = Path(out_root) / "books"
    book_dir = books_root / slug
    tmp_dir = books_root / f".tmp_{slug}"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    try:
        err_msg = None
        img_count = 0
        if ext == ".epub":
            title, blocks, img_count = _extract_epub(src_file, tmp_dir)
        elif ext == ".pdf":
            title, blocks, img_count, err_msg = _extract_pdf(src_file, tmp_dir)
        else:
            title, blocks = _extract_txt(src_file)

        if err_msg:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return {
                "status": "skipped",
                "file": str(src_file),
                "slug": slug,
                "message": err_msg,
            }

        if not blocks:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return {
                "status": "skipped",
                "file": str(src_file),
                "slug": slug,
                "message": "No readable text extracted",
            }

        book_text = "\n\n".join(blocks) + "\n"
        (tmp_dir / "book.bin").write_bytes(book_text.encode("utf-8"))
        (tmp_dir / "title.txt").write_text(title[:64] + "\n", encoding="utf-8")

        # Preserve existing book.pos if re-packing an existing slug
        saved_pos = None
        if (book_dir / "book.pos").exists():
            saved_pos = (book_dir / "book.pos").read_bytes()
        if book_dir.exists():
            shutil.rmtree(book_dir)
        tmp_dir.rename(book_dir)
        if saved_pos is not None:
            (book_dir / "book.pos").write_bytes(saved_pos)

        return {
            "status": "ok",
            "file": str(src_file),
            "slug": slug,
            "title": title,
            "paragraphs": len(blocks),
            "images": img_count,
            "bytes": len(book_text.encode("utf-8")),
            "out_dir": str(book_dir),
            "message": f"Packed '{title}' ({len(blocks)} blocks, {img_count} images)",
        }
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return {
            "status": "error",
            "file": str(src_file),
            "slug": slug,
            "message": str(exc),
        }


def main() -> int:
    ap = argparse.ArgumentParser(description="Pack EPUB/PDF/TXT files for CrowPanel E-Reader")
    ap.add_argument("files", nargs="+", help="Input .epub/.pdf/.txt files")
    ap.add_argument("--out-root", required=True, help="MicroSD root directory (writes to <out_root>/books/<slug>/)")
    args = ap.parse_args()

    out_root = Path(args.out_root)
    exit_code = 0
    for f in args.files:
        res = pack_book(Path(f), out_root)
        tag = res["status"].upper()
        print(f"[{tag}] {os.path.basename(f)}: {res['message']}")
        if res["status"] == "error":
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
