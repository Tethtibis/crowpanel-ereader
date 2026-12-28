#include <Arduino.h>
#include <SD.h>
#include <string.h>
#include "pins.h"
#include "power_bus.h"
#include "display_bus.h"
#include "font_engine.h"
#include "mode_reader.h"
#include "mode_pictures.h"

enum AppMode : uint8_t {
    MODE_READER = 0,
    MODE_LIBRARY,
    MODE_MENU,
    MODE_PICTURES
};

constexpr int HISTORY_CAP = 32;
constexpr uint32_t IDLE_SLEEP_MS = 20000; // 20s snappy active reading, then cut rails & deep sleep
constexpr int FULL_REFRESH_EVERY = 8;

struct RtcState {
    uint32_t magic;
    AppMode  mode;
    char     book_slug[48];
    char     book_title[48];
    uint32_t cur_offset;
    uint32_t next_offset;
    uint32_t file_size;
    int      font_family;
    int      font_size_idx;
    bool     dark_mode;
    int      menu_cursor;
    int      lib_cursor;
    int      pic_cursor;
    int      partial_count;
    uint32_t history[HISTORY_CAP];
    int      history_len;
};

RTC_DATA_ATTR static RtcState g_rtc;

static BookEntry g_books[MAX_BOOKS];
static int g_book_count = 0;

static PicEntry g_pics[MAX_PICS];
static int g_pic_count = 0;

static uint32_t g_last_activity_ms = 0;

static void history_push(uint32_t off) {
    if (g_rtc.history_len > 0 && g_rtc.history[g_rtc.history_len - 1] == off) return;
    if (g_rtc.history_len < HISTORY_CAP) {
        g_rtc.history[g_rtc.history_len++] = off;
    } else {
        memmove(&g_rtc.history[0], &g_rtc.history[1], (HISTORY_CAP - 1) * sizeof(uint32_t));
        g_rtc.history[HISTORY_CAP - 1] = off;
    }
}

static bool history_pop(uint32_t* out_off) {
    if (g_rtc.history_len <= 0) return false;
    *out_off = g_rtc.history[--g_rtc.history_len];
    return true;
}

static RefreshMode choose_refresh(bool force_full = false) {
    if (force_full || g_rtc.partial_count >= FULL_REFRESH_EVERY) {
        g_rtc.partial_count = 0;
        return REFRESH_FULL;
    }
    g_rtc.partial_count++;
    return REFRESH_PARTIAL;
}

static void save_active_book_pos() {
    if (g_rtc.book_slug[0] == '\0') return;
    BookPos bp;
    bp.offset = g_rtc.cur_offset;
    bp.font_family = g_rtc.font_family;
    bp.font_size_idx = g_rtc.font_size_idx;
    bp.dark_mode = g_rtc.dark_mode;
    bp.valid = true;
    reader_save_pos(g_rtc.book_slug, bp);
}

static void open_book(int idx) {
    if (idx < 0 || idx >= g_book_count) return;
    strncpy(g_rtc.book_slug, g_books[idx].slug, sizeof(g_rtc.book_slug) - 1);
    strncpy(g_rtc.book_title, g_books[idx].title, sizeof(g_rtc.book_title) - 1);
    g_rtc.history_len = 0;

    BookPos bp;
    if (reader_load_pos(g_rtc.book_slug, &bp)) {
        g_rtc.cur_offset = bp.offset;
        g_rtc.font_family = bp.font_family;
        g_rtc.font_size_idx = bp.font_size_idx;
        g_rtc.dark_mode = bp.dark_mode;
    } else {
        g_rtc.cur_offset = 0;
    }
    font_load(g_rtc.font_family, g_rtc.font_size_idx);
    g_rtc.mode = MODE_READER;
}

static void render_empty_sd_screen(bool sd_ok) {
    fb_clear(true);
    fb_draw_rect(10, 10, EPD_W - 20, EPD_H - 20, true);
    font_draw_cstr(26, 32, "CrowPanel E-Reader", true);
    fb_draw_hline(26, 62, EPD_W - 52, true);
    if (!sd_ok) {
        fb_draw_tiny_text(26, 84,  "MicroSD not detected (FAT32 required).", 1, true);
        fb_draw_tiny_text(26, 104, "Insert formatted microSD and press MENU.", 1, true);
    } else {
        fb_draw_tiny_text(26, 84,  "No books found in /books/ on microSD.", 1, true);
        fb_draw_tiny_text(26, 108, "How to load books from your PC:", 1, true);
        fb_draw_tiny_text(26, 126, "1. Insert microSD into your PC", 1, true);
        fb_draw_tiny_text(26, 142, "2. Run 'crowpack' -> Add EPUB/PDF/TXT", 1, true);
        fb_draw_tiny_text(26, 158, "3. Click 'Pack Books to SD' & eject", 1, true);
        fb_draw_tiny_text(26, 192, "Press MENU for Picture Mode or settings.", 1, true);
    }
    fb_draw_tiny_text(26, 256, "RADIO-SILENT | WIFI OFF | BLE OFF", 1, true);
    display_flush(REFRESH_FULL, g_rtc.dark_mode);
}

static void render_reader_screen(bool force_full = false) {
    if (g_rtc.book_slug[0] == '\0') {
        if (g_book_count > 0) open_book(0);
        else {
            render_empty_sd_screen(true);
            return;
        }
    }
    font_load(g_rtc.font_family, g_rtc.font_size_idx);
    bool is_img = false;
    bool ok = reader_render_page(
        g_rtc.book_slug,
        g_rtc.book_title,
        g_rtc.cur_offset,
        &g_rtc.next_offset,
        &g_rtc.file_size,
        &is_img
    );
    if (!ok) {
        render_empty_sd_screen(true);
        return;
    }
    // Inline illustrations always render crisp in normal polarity (or full refresh)
    display_flush(choose_refresh(force_full || is_img), is_img ? false : g_rtc.dark_mode);
    save_active_book_pos();
}

static void render_menu_screen(bool force_full = false) {
    font_load(FONT_FAMILY_SANS, 1); // 20px crisp menu font
    fb_clear(true);
    fb_draw_rect(8, 8, EPD_W - 16, EPD_H - 16, true);
    font_draw_cstr(22, 18, "MENU", true);
    fb_draw_hline(22, 46, EPD_W - 44, true);

    char items[7][48];
    snprintf(items[0], sizeof(items[0]), "Resume Reading");
    snprintf(items[1], sizeof(items[1]), "Library (%d books)", g_book_count);
    snprintf(items[2], sizeof(items[2]), "Font: %s Condensed", g_rtc.font_family == FONT_FAMILY_SERIF ? "Serif" : "Sans");
    snprintf(items[3], sizeof(items[3]), "Size: %d px", FONT_SIZES[g_rtc.font_size_idx]);
    snprintf(items[4], sizeof(items[4]), "Theme: %s", g_rtc.dark_mode ? "Dark Mode" : "Light Mode");
    snprintf(items[5], sizeof(items[5]), "Picture Mode (%d)", g_pic_count);
    snprintf(items[6], sizeof(items[6]), "Sleep Now");

    int y = 56;
    for (int i = 0; i < 7; i++) {
        bool sel = (i == g_rtc.menu_cursor);
        if (sel) {
            fb_fill_rect(20, y - 2, EPD_W - 40, 28, true);
            font_draw_cstr(30, y, items[i], false);
        } else {
            font_draw_cstr(30, y, items[i], true);
        }
        y += 30;
    }
    fb_draw_tiny_text(22, 274, "ROTARY: Move  |  PRESS: Select  |  EXIT: Back", 1, true);
    display_flush(choose_refresh(force_full), g_rtc.dark_mode);
}

static void render_library_screen(bool force_full = false) {
    if (g_book_count == 0) {
        render_empty_sd_screen(true);
        return;
    }
    font_load(FONT_FAMILY_SANS, 1);
    fb_clear(true);
    fb_draw_rect(8, 8, EPD_W - 16, EPD_H - 16, true);
    font_draw_cstr(22, 18, "LIBRARY", true);
    fb_draw_hline(22, 46, EPD_W - 44, true);

    constexpr int PER_PAGE = 7;
    int page_start = (g_rtc.lib_cursor / PER_PAGE) * PER_PAGE;
    int y = 56;
    for (int i = page_start; i < min(g_book_count, page_start + PER_PAGE); i++) {
        bool sel = (i == g_rtc.lib_cursor);
        if (sel) {
            fb_fill_rect(20, y - 2, EPD_W - 40, 28, true);
            font_draw_cstr(28, y, g_books[i].title, false);
        } else {
            font_draw_cstr(28, y, g_books[i].title, true);
        }
        y += 30;
    }
    fb_draw_tiny_text(22, 274, "ROTARY: Browse  |  PRESS: Open  |  EXIT: Menu", 1, true);
    display_flush(choose_refresh(force_full), g_rtc.dark_mode);
}

static void render_pictures_screen(bool force_full = false) {
    if (g_pic_count == 0) {
        font_load(FONT_FAMILY_SANS, 1);
        pictures_render_empty();
        display_flush(REFRESH_FULL, g_rtc.dark_mode);
        return;
    }
    if (g_rtc.pic_cursor < 0) g_rtc.pic_cursor = g_pic_count - 1;
    if (g_rtc.pic_cursor >= g_pic_count) g_rtc.pic_cursor = 0;

    if (pictures_render(g_pics[g_rtc.pic_cursor].name)) {
        display_flush(force_full ? REFRESH_FULL : REFRESH_FAST, false);
    }
}

static void handle_button(ButtonEvent ev) {
    if (ev == BTN_NONE) return;
    g_last_activity_ms = millis();

    if (g_rtc.mode == MODE_READER) {
        if (ev == BTN_NEXT) {
            if (g_rtc.next_offset > g_rtc.cur_offset && g_rtc.next_offset < g_rtc.file_size) {
                history_push(g_rtc.cur_offset);
                g_rtc.cur_offset = g_rtc.next_offset;
                render_reader_screen(false);
            }
        } else if (ev == BTN_PRV) {
            uint32_t prev = 0;
            if (!history_pop(&prev)) {
                prev = reader_find_prev_offset(g_rtc.book_slug, g_rtc.cur_offset);
            }
            if (prev != g_rtc.cur_offset) {
                g_rtc.cur_offset = prev;
                render_reader_screen(false);
            }
        } else if (ev == BTN_HOME || ev == BTN_OK) {
            g_rtc.mode = MODE_MENU;
            g_rtc.menu_cursor = 0;
            render_menu_screen(false);
        } else if (ev == BTN_EXIT) {
            save_active_book_pos();
            display_sleep();
            power_enter_deep_sleep();
        }
    } else if (g_rtc.mode == MODE_MENU) {
        if (ev == BTN_NEXT) {
            g_rtc.menu_cursor = (g_rtc.menu_cursor + 1) % 7;
            render_menu_screen(false);
        } else if (ev == BTN_PRV) {
            g_rtc.menu_cursor = (g_rtc.menu_cursor + 6) % 7;
            render_menu_screen(false);
        } else if (ev == BTN_EXIT || ev == BTN_HOME) {
            g_rtc.mode = MODE_READER;
            render_reader_screen(true);
        } else if (ev == BTN_OK) {
            switch (g_rtc.menu_cursor) {
                case 0: // Resume
                    g_rtc.mode = MODE_READER;
                    render_reader_screen(true);
                    break;
                case 1: // Library
                    g_rtc.mode = MODE_LIBRARY;
                    render_library_screen(false);
                    break;
                case 2: // Font family
                    g_rtc.font_family = (g_rtc.font_family == FONT_FAMILY_SANS) ? FONT_FAMILY_SERIF : FONT_FAMILY_SANS;
                    save_active_book_pos();
                    render_menu_screen(false);
                    break;
                case 3: // Font size
                    g_rtc.font_size_idx = (g_rtc.font_size_idx + 1) % FONT_SIZE_COUNT;
                    save_active_book_pos();
                    render_menu_screen(false);
                    break;
                case 4: // Light/Dark mode
                    g_rtc.dark_mode = !g_rtc.dark_mode;
                    save_active_book_pos();
                    render_menu_screen(true);
                    break;
                case 5: // Picture Mode
                    g_rtc.mode = MODE_PICTURES;
                    render_pictures_screen(true);
                    break;
                case 6: // Sleep Now
                    save_active_book_pos();
                    display_sleep();
                    power_enter_deep_sleep();
                    break;
            }
        }
    } else if (g_rtc.mode == MODE_LIBRARY) {
        if (ev == BTN_NEXT && g_book_count > 0) {
            g_rtc.lib_cursor = (g_rtc.lib_cursor + 1) % g_book_count;
            render_library_screen(false);
        } else if (ev == BTN_PRV && g_book_count > 0) {
            g_rtc.lib_cursor = (g_rtc.lib_cursor + g_book_count - 1) % g_book_count;
            render_library_screen(false);
        } else if (ev == BTN_OK && g_book_count > 0) {
            open_book(g_rtc.lib_cursor);
            render_reader_screen(true);
        } else if (ev == BTN_EXIT || ev == BTN_HOME) {
            g_rtc.mode = MODE_MENU;
            render_menu_screen(false);
        }
    } else if (g_rtc.mode == MODE_PICTURES) {
        if (ev == BTN_NEXT && g_pic_count > 0) {
            g_rtc.pic_cursor = (g_rtc.pic_cursor + 1) % g_pic_count;
            render_pictures_screen(false);
        } else if (ev == BTN_PRV && g_pic_count > 0) {
            g_rtc.pic_cursor = (g_rtc.pic_cursor + g_pic_count - 1) % g_pic_count;
            render_pictures_screen(false);
        } else if (ev == BTN_OK) {
            // Lock chosen picture on screen and sleep immediately with zero timers
            display_sleep();
            power_enter_deep_sleep();
        } else if (ev == BTN_EXIT || ev == BTN_HOME) {
            g_rtc.mode = MODE_MENU;
            render_menu_screen(true);
        }
    }
}

void setup() {
    Serial.begin(115200);
    power_init();
    power_epd_on();
    display_init_gpio();

    bool sd_ok = power_sd_mount();
    if (sd_ok) {
        g_book_count = reader_scan_books(g_books, MAX_BOOKS);
        g_pic_count  = pictures_scan(g_pics, MAX_PICS);
    }

    ButtonEvent wake_btn = power_get_wake_button();

    bool cold_boot = (g_rtc.magic != 0xC042E101UL);
    if (cold_boot) {
        memset(&g_rtc, 0, sizeof(g_rtc));
        g_rtc.magic = 0xC042E101UL;
        g_rtc.mode = MODE_READER;
        g_rtc.font_family = FONT_FAMILY_SANS;
        g_rtc.font_size_idx = 1; // 20px default
        g_rtc.dark_mode = false;
        if (sd_ok && g_book_count > 0) {
            open_book(0);
        }
    }

    if (!sd_ok) {
        render_empty_sd_screen(false);
        display_sleep();
        power_enter_deep_sleep();
    }

    font_load(g_rtc.font_family, g_rtc.font_size_idx);

    if (cold_boot) {
        Serial.printf("[CrowPanel] Cold boot OK | books=%d pics=%d | radio=SILENT\n", g_book_count, g_pic_count);
        render_reader_screen(true);
    } else if (wake_btn != BTN_NONE) {
        handle_button(wake_btn);
    } else {
        if (g_rtc.mode == MODE_PICTURES) render_pictures_screen(false);
        else if (g_rtc.mode == MODE_MENU) render_menu_screen(false);
        else if (g_rtc.mode == MODE_LIBRARY) render_library_screen(false);
        else render_reader_screen(false);
    }

    g_last_activity_ms = millis();
}

void loop() {
    ButtonEvent ev = power_poll_button();
    if (ev != BTN_NONE) {
        handle_button(ev);
    }
    if (millis() - g_last_activity_ms >= IDLE_SLEEP_MS) {
        save_active_book_pos();
        display_sleep();
        power_enter_deep_sleep();
    }
    delay(15);
}
