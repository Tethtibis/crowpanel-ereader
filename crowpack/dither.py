#!/usr/bin/env python3
"""
dither.py — 400x300 1-bit Atkinson dithering and SSD1683 raw bitmap packing
for CrowPanel 4.2" E-Paper (400x300, 15,000 bytes, MSB-first, 1=White, 0=Black).
Zero-Pip: stdlib + apt python3-pil.
"""

from PIL import Image, ImageEnhance, ImageOps

EPD_W = 400
EPD_H = 300
EPD_BYTES = (EPD_W // 8) * EPD_H  # 15,000 bytes


def fit_image(
    img: Image.Image,
    mode: str = "contain",
    width: int = EPD_W,
    height: int = EPD_H,
    bg: int = 255,
) -> Image.Image:
    """Convert image to grayscale and fit to (width, height) via contain/cover/stretch."""
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        canvas = Image.new("RGBA", rgba.size, (bg, bg, bg, 255))
        canvas.paste(rgba, mask=rgba.split()[3])
        gray = canvas.convert("L")
    else:
        gray = img.convert("L")

    mode = (mode or "contain").lower()
    if mode == "stretch":
        return gray.resize((width, height), Image.Resampling.LANCZOS)
    if mode == "cover":
        return ImageOps.fit(gray, (width, height), method=Image.Resampling.LANCZOS)

    # Default: contain (letterbox with bg)
    fitted = ImageOps.contain(gray, (width, height), method=Image.Resampling.LANCZOS)
    out = Image.new("L", (width, height), bg)
    ox = (width - fitted.width) // 2
    oy = (height - fitted.height) // 2
    out.paste(fitted, (ox, oy))
    return out


def adjust_image(img_l: Image.Image, contrast: float = 1.0, brightness: float = 1.0) -> Image.Image:
    out = img_l
    if abs(brightness - 1.0) > 1e-3:
        out = ImageEnhance.Brightness(out).enhance(brightness)
    if abs(contrast - 1.0) > 1e-3:
        out = ImageEnhance.Contrast(out).enhance(contrast)
    return out


def atkinson_dither(img_l: Image.Image) -> Image.Image:
    """
    1-bit Atkinson error diffusion on an 8-bit grayscale PIL image.
    Returns a PIL '1' image (255 = white, 0 = black).
    """
    w, h = img_l.size
    buf = list(img_l.tobytes())
    out = bytearray(w * h)

    for y in range(h):
        row = y * w
        row1 = row + w
        row2 = row + 2 * w
        for x in range(w):
            idx = row + x
            old = buf[idx]
            new = 255 if old >= 128 else 0
            out[idx] = new
            err = (old - new) >> 3  # 1/8th error (Atkinson diffuses 6/8 total)
            if err == 0:
                continue

            if x + 1 < w:
                v = buf[idx + 1] + err
                buf[idx + 1] = 0 if v < 0 else (255 if v > 255 else v)
            if x + 2 < w:
                v = buf[idx + 2] + err
                buf[idx + 2] = 0 if v < 0 else (255 if v > 255 else v)
            if y + 1 < h:
                if x > 0:
                    v = buf[row1 + x - 1] + err
                    buf[row1 + x - 1] = 0 if v < 0 else (255 if v > 255 else v)
                v = buf[row1 + x] + err
                buf[row1 + x] = 0 if v < 0 else (255 if v > 255 else v)
                if x + 1 < w:
                    v = buf[row1 + x + 1] + err
                    buf[row1 + x + 1] = 0 if v < 0 else (255 if v > 255 else v)
            if y + 2 < h:
                v = buf[row2 + x] + err
                buf[row2 + x] = 0 if v < 0 else (255 if v > 255 else v)

    return Image.frombytes("L", (w, h), bytes(out)).convert("1", dither=Image.Dither.NONE)


def pack_ssd1683(bw_img: Image.Image) -> bytes:
    """
    Pack a 400x300 PIL '1' image into 15,000 raw bytes for SSD1683:
    MSB-first, bit 1 = white, bit 0 = black.
    """
    if bw_img.size != (EPD_W, EPD_H):
        raise ValueError(f"Expected {(EPD_W, EPD_H)}, got {bw_img.size}")
    if bw_img.mode != "1":
        bw_img = bw_img.convert("1", dither=Image.Dither.NONE)
    raw = bw_img.tobytes()
    if len(raw) != EPD_BYTES:
        raise ValueError(f"Packed size mismatch: {len(raw)} != {EPD_BYTES}")
    return raw


def unpack_ssd1683(raw: bytes) -> Image.Image:
    """Unpack 15,000-byte SSD1683 buffer into a 400x300 PIL 'L' preview image."""
    if len(raw) != EPD_BYTES:
        raise ValueError(f"Expected {EPD_BYTES} bytes, got {len(raw)}")
    return Image.frombytes("1", (EPD_W, EPD_H), raw).convert("L")


def process_image_to_epd(
    img: Image.Image,
    mode: str = "contain",
    contrast: float = 1.0,
    brightness: float = 1.0,
    invert: bool = False,
) -> tuple[bytes, Image.Image]:
    """Full pipeline: fit -> adjust -> Atkinson dither -> SSD1683 15,000 bytes + preview."""
    fitted = fit_image(img, mode=mode)
    adj = adjust_image(fitted, contrast=contrast, brightness=brightness)
    if invert:
        adj = ImageOps.invert(adj)
    bw = atkinson_dither(adj)
    return pack_ssd1683(bw), bw.convert("L")
