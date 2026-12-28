#!/usr/bin/env python3
"""
crowpack.py — Zero-Pip Linux GUI & CLI companion packer for CrowPanel 4.2" E-Reader.
Tabs:
  1. Books        — Pack .epub / .pdf / .txt -> /books/<slug>/book.bin + img_###.bin
  2. Picture Mode — Batch-dither .jpg/.png/.webp -> /screensavers/<name>.bin (400x300 1-bit)
                    with live Atkinson 1-bit preview, fit/crop, contrast & brightness.

Zero-Pip: Python 3 stdlib + tkinter + apt python3-pil + poppler-utils.
"""

import argparse
import datetime
import os
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from crowpack_books import pack_book
from crowpack_pics import SUPPORTED_EXTS, pack_folder, pack_picture
from crowpack_xkcd import download_xkcd_ids, resolve_ids
from dither import EPD_H, EPD_W, process_image_to_epd
from font_baker import bake_all

BG_DARK = "#111111"
BG_PANEL = "#1C1C1C"
FG_TEXT = "#EAEAEA"
ACCENT = "#CC5500"
ACCENT_HOVER = "#E06611"
MUTED = "#888888"


def detect_sd_mount() -> str:
    """Auto-detect mounted removable FAT32/exFAT microSD under /media/<user>/."""
    user = os.environ.get("USER") or os.path.basename(os.path.expanduser("~"))
    media_root = Path("/media") / user
    if media_root.is_dir():
        candidates = sorted(
            [p for p in media_root.iterdir() if p.is_dir() and os.path.ismount(p)],
            key=lambda p: p.name,
        )
        # Prefer one that already has /fonts or /books
        for c in candidates:
            if (c / "fonts").is_dir() or (c / "books").is_dir():
                return str(c)
        if candidates:
            return str(candidates[0])
    return str(Path.home() / "crowpanel_sd")


class CrowPackApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("crowpack — CrowPanel 4.2\" E-Reader Packer")
        self.geometry("860x640")
        self.minsize(820, 600)
        self.configure(bg=BG_DARK)

        self.sd_var = tk.StringVar(value=detect_sd_mount())
        self.book_files: list[Path] = []
        self.pic_files: list[Path] = []
        self.preview_photo = None
        self.xkcd_preview_photo = None
        self.xkcd_cancel_event = threading.Event()
        self.current_preview_img: Image.Image | None = None

        self._setup_style()
        self._build_ui()

    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=BG_DARK, foreground=FG_TEXT, fieldbackground=BG_PANEL)
        style.configure("TFrame", background=BG_DARK)
        style.configure("Panel.TFrame", background=BG_PANEL)
        style.configure("TLabel", background=BG_DARK, foreground=FG_TEXT)
        style.configure("Muted.TLabel", background=BG_DARK, foreground=MUTED)
        style.configure("TNotebook", background=BG_DARK, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG_PANEL, foreground=FG_TEXT, padding=(14, 6))
        style.map("TNotebook.Tab", background=[("selected", ACCENT)], foreground=[("selected", "#FFFFFF")])
        style.configure("Accent.TButton", background=ACCENT, foreground="#FFFFFF", padding=(10, 6))
        style.map("Accent.TButton", background=[("active", ACCENT_HOVER)])
        style.configure("TButton", background=BG_PANEL, foreground=FG_TEXT, padding=(8, 5))
        style.map("TButton", background=[("active", "#2A2A2A")])

    def _build_ui(self):
        # Top bar: MicroSD target root
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="MicroSD Root:", font=("Sans", 10, "bold")).pack(side="left")
        ttk.Entry(top, textvariable=self.sd_var, width=48).pack(side="left", padx=8, fill="x", expand=True)
        ttk.Button(top, text="Auto-Detect", command=self._auto_detect_sd).pack(side="left", padx=3)
        ttk.Button(top, text="Browse...", command=self._browse_sd).pack(side="left", padx=3)
        ttk.Button(top, text="Bake Fonts", command=self._bake_fonts).pack(side="left", padx=3)

        # Notebook
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=(0, 6))

        books_tab = ttk.Frame(nb, padding=10)
        pics_tab = ttk.Frame(nb, padding=10)
        xkcd_tab = ttk.Frame(nb, padding=10)
        nb.add(books_tab, text="  Books (EPUB / PDF / TXT)  ")
        nb.add(pics_tab, text="  Picture Mode (400x300 1-bit)  ")
        nb.add(xkcd_tab, text="  xkcd Comics  ")

        self._build_books_tab(books_tab)
        self._build_pics_tab(pics_tab)
        self._build_xkcd_tab(xkcd_tab)

        # Log console
        log_frame = ttk.Frame(self, padding=(10, 0, 10, 10))
        log_frame.pack(fill="x")
        ttk.Label(log_frame, text="Output Log:", style="Muted.TLabel").pack(anchor="w")
        self.log_text = tk.Text(
            log_frame,
            height=7,
            bg="#0A0A0A",
            fg="#D8D8D8",
            insertbackground=ACCENT,
            relief="flat",
            font=("Monospace", 9),
        )
        self.log_text.pack(fill="x")
        self._log("Ready. Select microSD root, add books or pictures, and click Pack.")

    def _build_books_tab(self, parent):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="+ Add Books", command=self._add_books).pack(side="left")
        ttk.Button(bar, text="+ Add Folder", command=self._add_book_folder).pack(side="left", padx=6)
        ttk.Button(bar, text="Remove Selected", command=self._remove_selected_books).pack(side="left", padx=2)
        ttk.Button(bar, text="Clear List", command=self._clear_books).pack(side="left", padx=6)
        ttk.Button(bar, text="Pack Books to SD", style="Accent.TButton", command=self._pack_books).pack(side="right")

        self.book_list = tk.Listbox(
            parent,
            bg=BG_PANEL,
            fg=FG_TEXT,
            selectbackground=ACCENT,
            selectmode=tk.EXTENDED,
            relief="flat",
            font=("Monospace", 10),
        )
        self.book_list.pack(fill="both", expand=True)
        self.book_list.bind("<Delete>", lambda _e: self._remove_selected_books())

        hint = (
            "Multi-select with Ctrl/Shift in '+ Add Books' or use '+ Add Folder' to scan subfolders recursively. "
            "Writes /books/<slug>/book.bin + inline Atkinson-dithered img_###.bin; scanned PDFs are warned & skipped."
        )
        ttk.Label(parent, text=hint, style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

    def _build_pics_tab(self, parent):
        left = ttk.Frame(parent)
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))

        btn_bar = ttk.Frame(left)
        btn_bar.pack(fill="x", pady=(0, 6))
        ttk.Button(btn_bar, text="+ Add Images", command=self._add_pics).pack(side="left")
        ttk.Button(btn_bar, text="+ Add Folder", command=self._add_pic_folder).pack(side="left", padx=4)
        ttk.Button(btn_bar, text="Clear", command=self._clear_pics).pack(side="left", padx=4)

        self.pic_list = tk.Listbox(
            left,
            bg=BG_PANEL,
            fg=FG_TEXT,
            selectbackground=ACCENT,
            relief="flat",
            font=("Monospace", 9),
        )
        self.pic_list.pack(fill="both", expand=True)
        self.pic_list.bind("<<ListboxSelect>>", lambda _e: self._update_preview())

        # Controls
        ctrl = ttk.Frame(left, padding=(0, 8, 0, 0))
        ctrl.pack(fill="x")

        self.fit_var = tk.StringVar(value="cover")
        fit_row = ttk.Frame(ctrl)
        fit_row.pack(fill="x", pady=2)
        ttk.Label(fit_row, text="Fit / Crop:").pack(side="left")
        for m in ("cover", "contain", "stretch"):
            ttk.Radiobutton(
                fit_row, text=m.title(), value=m, variable=self.fit_var, command=self._update_preview
            ).pack(side="left", padx=6)

        self.contrast_var = tk.DoubleVar(value=1.15)
        self.brightness_var = tk.DoubleVar(value=1.0)
        self.invert_var = tk.BooleanVar(value=False)

        c_row = ttk.Frame(ctrl)
        c_row.pack(fill="x", pady=2)
        ttk.Label(c_row, text="Contrast:  ", width=11).pack(side="left")
        ttk.Scale(
            c_row, from_=0.5, to=2.2, variable=self.contrast_var, command=lambda _v: self._update_preview()
        ).pack(side="left", fill="x", expand=True)

        b_row = ttk.Frame(ctrl)
        b_row.pack(fill="x", pady=2)
        ttk.Label(b_row, text="Brightness:", width=11).pack(side="left")
        ttk.Scale(
            b_row, from_=0.5, to=1.8, variable=self.brightness_var, command=lambda _v: self._update_preview()
        ).pack(side="left", fill="x", expand=True)

        opt_row = ttk.Frame(ctrl)
        opt_row.pack(fill="x", pady=(4, 0))
        ttk.Checkbutton(
            opt_row, text="Invert B&W", variable=self.invert_var, command=self._update_preview
        ).pack(side="left")
        ttk.Button(
            opt_row, text="Pack Pictures to SD", style="Accent.TButton", command=self._pack_pics
        ).pack(side="right")

        # Right: Live 400x300 1-bit preview
        right = ttk.Frame(parent)
        right.pack(side="right", fill="y")
        ttk.Label(right, text="Live 400x300 1-bit Atkinson Preview", font=("Sans", 10, "bold")).pack(anchor="w")
        self.preview_canvas = tk.Canvas(
            right, width=EPD_W, height=EPD_H, bg="#FFFFFF", highlightthickness=2, highlightbackground=ACCENT
        )
        self.preview_canvas.pack(pady=(6, 4))
        self.preview_canvas.create_text(
            EPD_W // 2, EPD_H // 2, text="Select an image to preview", fill="#555555", font=("Sans", 11)
        )
        ttk.Label(right, text="Output: /screensavers/<name>.bin (15,000 bytes)", style="Muted.TLabel").pack(anchor="w")

    def _log(self, msg: str):
        self.log_text.insert("end", msg + "\n")
        self.log_text.see("end")

    def _auto_detect_sd(self):
        p = detect_sd_mount()
        self.sd_var.set(p)
        self._log(f"SD root set to: {p}")

    def _browse_sd(self):
        d = filedialog.askdirectory(initialdir=self.sd_var.get() or "/media")
        if d:
            self.sd_var.set(d)

    def _bake_fonts(self):
        out_dir = Path(self.sd_var.get()) / "fonts"
        try:
            results = bake_all(out_dir)
            self._log(f"[OK] Baked {len(results)} condensed bitmap fonts into {out_dir}")
        except Exception as exc:
            self._log(f"[ERROR] Font bake failed: {exc}")
            messagebox.showerror("Font Bake Error", str(exc))

    def _add_books(self):
        raw = filedialog.askopenfilenames(
            title="Select EPUB, PDF, or TXT books (Ctrl/Shift for multiple)",
            filetypes=[("E-Books", "*.epub *.pdf *.txt *.EPUB *.PDF *.TXT"), ("All files", "*.*")],
        )
        files = self.tk.splitlist(raw) if raw else ()
        added = 0
        for f in files:
            p = Path(f)
            if p.is_file() and p not in self.book_files:
                self.book_files.append(p)
                self.book_list.insert("end", str(p))
                added += 1
        if added:
            self._log(f"Added {added} book(s) to queue.")

    def _add_book_folder(self):
        d = filedialog.askdirectory(title="Select Folder of Books (scans subfolders)")
        if not d:
            return
        book_exts = {".epub", ".pdf", ".txt"}
        added = 0
        for p in sorted(Path(d).rglob("*")):
            if p.is_file() and p.suffix.lower() in book_exts and p not in self.book_files:
                self.book_files.append(p)
                self.book_list.insert("end", str(p))
                added += 1
        self._log(f"Scanned {d}: added {added} book(s) (.epub/.pdf/.txt).")

    def _remove_selected_books(self):
        sel = list(self.book_list.curselection())
        for idx in reversed(sel):
            self.book_list.delete(idx)
            del self.book_files[idx]

    def _clear_books(self):
        self.book_files.clear()
        self.book_list.delete(0, "end")

    def _pack_books(self):
        if not self.book_files:
            messagebox.showinfo("No Books", "Add at least one .epub, .pdf, or .txt file first.")
            return
        out_root = Path(self.sd_var.get())
        files = list(self.book_files)

        def worker():
            ok_cnt = 0
            skip_cnt = 0
            for f in files:
                res = pack_book(f, out_root)
                if res["status"] == "ok":
                    ok_cnt += 1
                else:
                    skip_cnt += 1
                self.after(0, self._log, f"[{res['status'].upper()}] {f.name}: {res['message']}")
            self.after(0, self._log, f"Done: {ok_cnt} packed, {skip_cnt} skipped/failed.")

        threading.Thread(target=worker, daemon=True).start()

    def _add_pics(self):
        raw = filedialog.askopenfilenames(
            title="Select Picture Mode Images (Ctrl/Shift for multiple)",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.webp *.bmp *.JPG *.JPEG *.PNG *.WEBP"), ("All files", "*.*")],
        )
        files = self.tk.splitlist(raw) if raw else ()
        for f in files:
            p = Path(f)
            if p.is_file() and p not in self.pic_files:
                self.pic_files.append(p)
                self.pic_list.insert("end", p.name)
        if self.pic_files and not self.pic_list.curselection():
            self.pic_list.selection_set(0)
            self._update_preview()

    def _add_pic_folder(self):
        d = filedialog.askdirectory(title="Select Folder of Images (scans subfolders)")
        if not d:
            return
        added = 0
        for p in sorted(Path(d).rglob("*")):
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS and p not in self.pic_files:
                self.pic_files.append(p)
                self.pic_list.insert("end", p.name)
                added += 1
        self._log(f"Scanned {d}: added {added} image(s).")
        if self.pic_files and not self.pic_list.curselection():
            self.pic_list.selection_set(0)
            self._update_preview()

    def _clear_pics(self):
        self.pic_files.clear()
        self.pic_list.delete(0, "end")
        self.preview_canvas.delete("all")

    def _update_preview(self):
        sel = self.pic_list.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self.pic_files):
            return
        try:
            with Image.open(self.pic_files[idx]) as im:
                _, preview_l = process_image_to_epd(
                    im,
                    mode=self.fit_var.get(),
                    contrast=self.contrast_var.get(),
                    brightness=self.brightness_var.get(),
                    invert=self.invert_var.get(),
                )
            self.preview_photo = ImageTk.PhotoImage(preview_l)
            self.preview_canvas.delete("all")
            self.preview_canvas.create_image(0, 0, anchor="nw", image=self.preview_photo)
        except Exception as exc:
            self._log(f"[PREVIEW ERROR] {exc}")

    def _pack_pics(self):
        if not self.pic_files:
            messagebox.showinfo("No Pictures", "Add at least one image or folder first.")
            return
        out_root = Path(self.sd_var.get())
        files = list(self.pic_files)
        mode = self.fit_var.get()
        contrast = self.contrast_var.get()
        brightness = self.brightness_var.get()
        invert = self.invert_var.get()

        def worker():
            ok_cnt = 0
            for f in files:
                res = pack_picture(f, out_root, mode=mode, contrast=contrast, brightness=brightness, invert=invert)
                if res["status"] == "ok":
                    ok_cnt += 1
                self.after(0, self._log, f"[{res['status'].upper()}] {f.name}: {res['message']}")
            self.after(0, self._log, f"Picture Mode pack complete: {ok_cnt}/{len(files)} written to {out_root / 'screensavers'}")

        threading.Thread(target=worker, daemon=True).start()

    def _build_xkcd_tab(self, parent):
        left = ttk.Frame(parent)
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))

        ttk.Label(left, text="Download xkcd Comics to /screensavers/", font=("Sans", 11, "bold")).pack(anchor="w", pady=(0, 8))

        self.xkcd_presets = [
            ("Latest Week (3 comics)", "week"),
            ("Latest Month (12 comics)", "month"),
            ("Latest 25 comics", "latest25"),
            ("Latest 50 comics", "latest50"),
            ("Random 10 comics", "random10"),
            ("Random 25 comics", "random25"),
            ("Full Year Archive", "year"),
            ("Custom ID Range", "range"),
        ]
        self.xkcd_preset_var = tk.StringVar(value=self.xkcd_presets[0][0])

        row1 = ttk.Frame(left)
        row1.pack(fill="x", pady=4)
        ttk.Label(row1, text="Timeframe:", width=12).pack(side="left")
        preset_box = ttk.Combobox(
            row1,
            textvariable=self.xkcd_preset_var,
            values=[p[0] for p in self.xkcd_presets],
            state="readonly",
            width=26,
        )
        preset_box.pack(side="left", fill="x", expand=True)
        preset_box.bind("<<ComboboxSelected>>", lambda _e: self._on_xkcd_preset_change())

        cur_year = datetime.date.today().year
        years = [str(y) for y in range(cur_year, 2005, -1)]
        self.xkcd_year_var = tk.StringVar(value=str(cur_year))
        self.xkcd_year_row = ttk.Frame(left)
        ttk.Label(self.xkcd_year_row, text="Archive Year:", width=12).pack(side="left")
        ttk.Combobox(
            self.xkcd_year_row,
            textvariable=self.xkcd_year_var,
            values=years,
            state="readonly",
            width=12,
        ).pack(side="left")

        self.xkcd_start_var = tk.StringVar(value="1")
        self.xkcd_end_var = tk.StringVar(value="25")
        self.xkcd_range_row = ttk.Frame(left)
        ttk.Label(self.xkcd_range_row, text="Comic IDs:", width=12).pack(side="left")
        ttk.Entry(self.xkcd_range_row, textvariable=self.xkcd_start_var, width=8).pack(side="left")
        ttk.Label(self.xkcd_range_row, text=" to ").pack(side="left")
        ttk.Entry(self.xkcd_range_row, textvariable=self.xkcd_end_var, width=8).pack(side="left")

        self.xkcd_title_var = tk.BooleanVar(value=True)
        self.xkcd_skip_var = tk.BooleanVar(value=True)
        opts = ttk.Frame(left, padding=(0, 8, 0, 8))
        opts.pack(fill="x")
        ttk.Checkbutton(opts, text="Add #Num: Title header bar", variable=self.xkcd_title_var).pack(anchor="w")
        ttk.Checkbutton(opts, text="Skip comics already on SD", variable=self.xkcd_skip_var).pack(anchor="w", pady=(2, 0))

        self.xkcd_progress = ttk.Progressbar(left, mode="determinate")
        self.xkcd_progress.pack(fill="x", pady=(6, 4))
        self.xkcd_status_var = tk.StringVar(value="Idle — uses public xkcd JSON API (offline on CrowPanel).")
        ttk.Label(left, textvariable=self.xkcd_status_var, style="Muted.TLabel").pack(anchor="w")

        btn_row = ttk.Frame(left, padding=(0, 10, 0, 0))
        btn_row.pack(fill="x")
        self.xkcd_dl_btn = ttk.Button(
            btn_row, text="Download & Pack to SD", style="Accent.TButton", command=self._start_xkcd_download
        )
        self.xkcd_dl_btn.pack(side="left")
        ttk.Button(btn_row, text="Stop", command=self._stop_xkcd_download).pack(side="left", padx=8)

        # Right: Live 400x300 preview of downloaded comic
        right = ttk.Frame(parent)
        right.pack(side="right", fill="y")
        ttk.Label(right, text="Latest Downloaded 400x300 1-bit Preview", font=("Sans", 10, "bold")).pack(anchor="w")
        self.xkcd_canvas = tk.Canvas(
            right, width=EPD_W, height=EPD_H, bg="#FFFFFF", highlightthickness=2, highlightbackground=ACCENT
        )
        self.xkcd_canvas.pack(pady=(6, 4))
        self.xkcd_canvas.create_text(
            EPD_W // 2, EPD_H // 2, text="Comics preview here during download", fill="#555555", font=("Sans", 11)
        )
        ttk.Label(right, text="Output: /screensavers/xkcd_####.bin (15,000 bytes)", style="Muted.TLabel").pack(anchor="w")

    def _on_xkcd_preset_change(self):
        label = self.xkcd_preset_var.get()
        key = dict(self.xkcd_presets).get(label, "week")
        self.xkcd_year_row.pack_forget()
        self.xkcd_range_row.pack_forget()
        if key == "year":
            self.xkcd_year_row.pack(fill="x", pady=4, after=self.xkcd_year_row.master.winfo_children()[1])
        elif key == "range":
            self.xkcd_range_row.pack(fill="x", pady=4, after=self.xkcd_range_row.master.winfo_children()[1])

    def _stop_xkcd_download(self):
        self.xkcd_cancel_event.set()
        self.xkcd_status_var.set("Stopping after current comic...")

    def _start_xkcd_download(self):
        label = self.xkcd_preset_var.get()
        preset = dict(self.xkcd_presets).get(label, "week")
        year = int(self.xkcd_year_var.get()) if preset == "year" else None
        start_id = int(self.xkcd_start_var.get() or 1) if preset == "range" else None
        end_id = int(self.xkcd_end_var.get() or 25) if preset == "range" else None
        out_root = Path(self.sd_var.get())
        show_title = self.xkcd_title_var.get()
        skip_existing = self.xkcd_skip_var.get()

        self.xkcd_cancel_event.clear()
        self.xkcd_dl_btn.configure(state="disabled")
        self.xkcd_progress.configure(value=0, maximum=100)
        self.xkcd_status_var.set("Querying xkcd API...")
        self._log(f"xkcd: resolving '{label}'...")

        def worker():
            try:
                ids, latest = resolve_ids(preset, year=year, start_id=start_id, end_id=end_id)
                if not ids:
                    self.after(0, self._log, f"[WARN] No xkcd comics found for '{label}'.")
                    self.after(0, self.xkcd_status_var.set, "No comics found for selection.")
                    return

                self.after(0, self._log, f"xkcd: latest is #{latest}; downloading {len(ids)} comic(s) to {out_root / 'screensavers'}...")
                self.after(0, lambda: self.xkcd_progress.configure(maximum=len(ids), value=0))

                def on_prog(done, total, msg, preview_l):
                    def _ui():
                        self.xkcd_progress.configure(value=done)
                        self.xkcd_status_var.set(f"{done}/{total} — {msg}")
                        self._log(msg)
                        if preview_l is not None:
                            self.xkcd_preview_photo = ImageTk.PhotoImage(preview_l)
                            self.xkcd_canvas.delete("all")
                            self.xkcd_canvas.create_image(0, 0, anchor="nw", image=self.xkcd_preview_photo)
                    self.after(0, _ui)

                summary = download_xkcd_ids(
                    ids,
                    out_root,
                    show_title=show_title,
                    skip_existing=skip_existing,
                    progress_cb=on_prog,
                    cancel_event=self.xkcd_cancel_event,
                )
                done_msg = f"xkcd complete: {summary['packed']} packed, {summary['skipped']} skipped, {summary['failed']} failed."
                self.after(0, self._log, done_msg)
                self.after(0, self.xkcd_status_var.set, done_msg)
            except Exception as exc:
                self.after(0, self._log, f"[ERROR] xkcd download failed: {exc}")
                self.after(0, self.xkcd_status_var.set, f"Error: {exc}")
            finally:
                self.after(0, lambda: self.xkcd_dl_btn.configure(state="normal"))

        threading.Thread(target=worker, daemon=True).start()


def run_cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="crowpack", description="CrowPanel 4.2\" E-Reader Packer (GUI & CLI)")
    sub = ap.add_subparsers(dest="cmd")

    p_b = sub.add_parser("books", help="Pack EPUB/PDF/TXT files")
    p_b.add_argument("files", nargs="+")
    p_b.add_argument("--out-root", default=detect_sd_mount())

    p_p = sub.add_parser("pics", help="Pack images for Picture Mode")
    p_p.add_argument("inputs", nargs="+")
    p_p.add_argument("--out-root", default=detect_sd_mount())
    p_p.add_argument("--mode", choices=["cover", "contain", "stretch"], default="cover")
    p_p.add_argument("--contrast", type=float, default=1.15)
    p_p.add_argument("--brightness", type=float, default=1.0)
    p_p.add_argument("--invert", action="store_true")

    p_f = sub.add_parser("fonts", help="Bake condensed bitmap fonts to <out-root>/fonts/")
    p_f.add_argument("--out-root", default=detect_sd_mount())

    p_x = sub.add_parser("xkcd", help="Download xkcd comics to <out-root>/screensavers/")
    p_x.add_argument(
        "--preset",
        choices=["week", "month", "latest25", "latest50", "random10", "random25", "year", "range"],
        default="week",
    )
    p_x.add_argument("--year", type=int, default=None)
    p_x.add_argument("--start", type=int, default=None)
    p_x.add_argument("--end", type=int, default=None)
    p_x.add_argument("--out-root", default=detect_sd_mount())
    p_x.add_argument("--no-title", action="store_true")
    p_x.add_argument("--overwrite", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "books":
        rc = 0
        for f in args.files:
            res = pack_book(Path(f), Path(args.out_root))
            print(f"[{res['status'].upper()}] {Path(f).name}: {res['message']}")
            if res["status"] == "error":
                rc = 1
        return rc
    if args.cmd == "pics":
        rc = 0
        for inp in args.inputs:
            p = Path(inp)
            items = pack_folder(p, Path(args.out_root), args.mode, args.contrast, args.brightness, args.invert) if p.is_dir() else [
                pack_picture(p, Path(args.out_root), args.mode, args.contrast, args.brightness, args.invert)
            ]
            for res in items:
                print(f"[{res['status'].upper()}] {Path(res['file']).name}: {res['message']}")
                if res["status"] == "error":
                    rc = 1
        return rc
    if args.cmd == "fonts":
        results = bake_all(Path(args.out_root) / "fonts")
        for r in results:
            print(f"[OK] {r['family']:5s} {r['px_size']:2d}px -> {r['file']} ({r['bytes']} bytes)")
        return 0
    if args.cmd == "xkcd":
        ids, latest = resolve_ids(args.preset, year=args.year, start_id=args.start, end_id=args.end)
        print(f"Latest xkcd is #{latest}. Downloading {len(ids)} comic(s)...")
        summary = download_xkcd_ids(
            ids,
            Path(args.out_root),
            show_title=not args.no_title,
            skip_existing=not args.overwrite,
            progress_cb=lambda d, t, m, _p: print(f"({d}/{t}) {m}"),
        )
        print(f"Done: {summary['packed']} packed, {summary['skipped']} skipped, {summary['failed']} failed.")
        return 0

    app = CrowPackApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(run_cli(sys.argv[1:]))
