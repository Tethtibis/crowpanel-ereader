# CrowPanel 4.2" Radio-Silent E-Reader & `crowpack`

A distraction-free, **100% offline / radio-silent** E-Reader OS for the **Elecrow CrowPanel 4.2" ESP32-S3 E-Paper Display (SKU `DIE073005`, V1.2 panel revision)** paired with **`crowpack`**, a Zero-Pip Linux GUI/CLI companion packer.

## Features

### CrowPanel 4.2" Firmware (`firmware/`)
* **Strictly Radio-Silent:** Zero Wi-Fi or Bluetooth stacks compiled or linked.
* **True Deep Sleep:** Hard-cuts `EPD_PWR` (`GPIO 7`), `SD_PWR` (`GPIO 42`), and `PWR_LED` (`GPIO 41`), isolates SPI pins, and enters ESP32-S3 deep sleep after 20s idle (or immediately via `EXIT` / Picture Mode `OK`), waking on any of the 5 controls (`GPIO 1, 2, 4, 5, 6`).
* **V1.2 Panel Support:** Implements the verified V1.2 400×300 1-bit waveform (`0x17 0xA5` auto-refresh, ~730ms) with Light/Dark mode XOR inversion.
* **Crisp Condensed Typography:** Loads pre-baked `.bfnt` proportional bitmap fonts (`Sans Condensed` & `Serif Condensed` in `16, 20, 24, 28px`) from `/fonts/` on microSD.
* **Per-Book Sidecar Bookmarks:** Saves exact UTF-8 byte offsets + font/theme preferences in `/books/<slug>/book.pos` so changing font size mid-book never loses your place.
* **Inline Book Illustrations:** Renders full-screen 400×300 Atkinson-dithered illustrations embedded in EPUBs and PDFs.
* **Manual Picture Mode (No Book Covers on Sleep):** Browse up to 512 packed 400×300 1-bit bitmaps in `/screensavers/` with the rotary dial and lock any image on screen with zero timers and zero sleep power draw.

### `crowpack` Companion Packer (`crowpack/`)
* **Zero-Pip Linux App:** Python 3 stdlib + `tkinter` + system `python3-pil` / `python3-pil.imagetk` / `poppler-utils` (installable as a native `.deb` package).
* **Books Tab:** Batch-packs `.epub`, `.pdf`, and `.txt` (multi-select or recursive folder scan), strips PDF headers/footers/page numbers, reflows hard-wrapped lines, extracts & dithers illustrations, and warns/skips image-only scanned PDFs (`No text layer - OCR required`).
* **Picture Mode Tab:** Batch-converts `.jpg`/`.png`/`.webp`/`.bmp` into 15,000-byte 400×300 1-bit Atkinson-dithered bitmaps with live preview, crop/fit (`cover`/`contain`/`stretch`), contrast, brightness, and invert controls.
* **xkcd Comics Tab & CLI:** On-demand downloader using the public xkcd JSON API (`Latest Week`, `Latest Month`, `Latest 25/50`, `Random 10/25`, `Full Year Archive`, or `Custom ID Range`) writing straight to `/screensavers/xkcd_####.bin` while keeping the CrowPanel offline.

---

## Verified Hardware Pinout (`DIE073005` / CrowPanel 4.2" V1.2)

| Subsystem | Signal | ESP32-S3 GPIO | Notes |
| :--- | :--- | :--- | :--- |
| **Power Rails** | `EPD_PWR` | `GPIO 7` | `HIGH` = ON, cut `LOW` in deep sleep |
| **Power Rails** | `SD_PWR` | `GPIO 42` | `HIGH` = ON, cut `LOW` in deep sleep |
| **Power Rails** | `PWR_LED` | `GPIO 41` | Kept `LOW` to conserve battery |
| **EPD SPI** | `SCK / MOSI / CS / DC / RES / BUSY` | `12 / 11 / 45 / 46 / 47 / 48` | 400×300 1-bit V1.2 panel |
| **MicroSD HSPI** | `SCK / MISO / MOSI / CS` | `39 / 13 / 40 / 10` | Dedicated HSPI bus, FAT32 |
| **Controls** | `EXIT / HOME / NEXT / OK / PRV` | `1 / 2 / 4 / 5 / 6` | Active-LOW, all RTC-wake capable |

---

## Installation & Quick Start

### 1. Install `crowpack` on Debian / Ubuntu / Mint / MX Linux
Download `crowpack_1.0.0_all.deb` from the [Releases](../../releases) page (or build it with `./packaging/build_deb.sh`), then install:
```bash
sudo apt install ./crowpack_1.0.0_all.deb
```
Launch from your desktop menu (**CrowPack E-Reader Packer**) or terminal (`crowpack`).

CLI usage is also supported:
```bash
crowpack fonts --out-root /media/$USER/<SD_LABEL>
crowpack books mybook.epub --out-root /media/$USER/<SD_LABEL>
crowpack pics ~/Pictures/ --mode cover --out-root /media/$USER/<SD_LABEL>
crowpack xkcd --preset week --out-root /media/$USER/<SD_LABEL>
```

### 2. Flash the CrowPanel 4.2" Firmware
Requires [PlatformIO CLI](https://platformio.org/install/cli):
```bash
cd firmware
pio run -t upload
```

### 3. Prepare Your MicroSD (FAT32)
1. Click **Bake Fonts** in `crowpack` (seeds `/fonts/sans_{16,20,24,28}.bfnt` and `serif_{16,20,24,28}.bfnt`).
2. Add EPUB/PDF/TXT files in the **Books** tab and click **Pack Books to SD**.
3. Optionally add images in **Picture Mode** or download comics in **xkcd Comics**.
4. Safely eject the microSD and insert it into the CrowPanel.

### Controls
* **Rotary Up / Down:** Previous / Next page (or move menu cursor)
* **MENU (`HOME`) or Rotary Press (`OK`):** Open Menu (Library, Sans/Serif Condensed, Size 16–28px, Light/Dark Mode, Picture Mode, Sleep)
* **EXIT:** Back (or immediate deep sleep from Reader)
* **Picture Mode:** Rotary Up/Down cycles images; Rotary Press (`OK`) locks the image and enters deep sleep immediately.

---

## Provenance & License

* **Hardware Verification & Systems Architecture:** Tethtibis (empirical hardware testing on Elecrow CrowPanel 4.2" ESP32-S3 V1.2).
* **AI Orchestration:** Built with **The Rykr Framework (v4.0)** (`https://github.com/Tethtibis/rykr-framework`, Gemini reasoning engine under the 4-Stage Genesis Pipeline).
* **License:** MIT — see [LICENSE](LICENSE).
