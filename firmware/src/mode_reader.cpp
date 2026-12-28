#include "mode_reader.h"
#include "display_bus.h"
#include "font_engine.h"
#include "pins.h"
#include <SD.h>
#include <string.h>
#include <stdlib.h>

constexpr int MARGIN_X = 12;
constexpr int MARGIN_TOP = 10;
constexpr int STATUS_H = 18;
constexpr int TEXT_MAX_W = EPD_W - 2 * MARGIN_X;
constexpr int TEXT_MAX_Y = EPD_H - STATUS_H - 6;

static int cmp_books(const void* a, const void* b) {
    const BookEntry* ba = (const BookEntry*)a;
    const BookEntry* bb = (const BookEntry*)b;
    return strcasecmp(ba->title, bb->title);
}

int reader_scan_books(BookEntry* out_list, int max_count) {
    File root = SD.open("/books");
    if (!root || !root.isDirectory()) return 0;

    int count = 0;
    File entry = root.openNextFile();
    while (entry && count < max_count) {
        if (entry.isDirectory()) {
            const char* raw_name = entry.name();
            const char* slug = strrchr(raw_name, '/');
            slug = slug ? (slug + 1) : raw_name;
            if (slug[0] != '.' && slug[0] != '\0') {
                char bin_path[96];
                snprintf(bin_path, sizeof(bin_path), "/books/%s/book.bin", slug);
                if (SD.exists(bin_path)) {
                    strncpy(out_list[count].slug, slug, sizeof(out_list[count].slug) - 1);
                    out_list[count].slug[sizeof(out_list[count].slug) - 1] = '\0';

                    char title_path[96];
                    snprintf(title_path, sizeof(title_path), "/books/%s/title.txt", slug);
                    File tf = SD.open(title_path, FILE_READ);
                    if (tf) {
                        size_t n = tf.readBytesUntil('\n', out_list[count].title, sizeof(out_list[count].title) - 1);
                        out_list[count].title[n] = '\0';
                        while (n > 0 && (out_list[count].title[n - 1] == '\r' || out_list[count].title[n - 1] == ' ')) {
                            out_list[count].title[--n] = '\0';
                        }
                        tf.close();
                    } else {
                        strncpy(out_list[count].title, slug, sizeof(out_list[count].title) - 1);
                        out_list[count].title[sizeof(out_list[count].title) - 1] = '\0';
                    }
                    count++;
                }
            }
        }
        entry.close();
        entry = root.openNextFile();
    }
    root.close();

    if (count > 1) {
        qsort(out_list, count, sizeof(BookEntry), cmp_books);
    }
    return count;
}

bool reader_load_pos(const char* slug, BookPos* out_pos) {
    out_pos->offset = 0;
    out_pos->font_family = FONT_FAMILY_SANS;
    out_pos->font_size_idx = 1;
    out_pos->dark_mode = false;
    out_pos->valid = false;

    char path[96];
    snprintf(path, sizeof(path), "/books/%s/book.pos", slug);
    File f = SD.open(path, FILE_READ);
    if (!f) return false;

    char line[64];
    while (f.available()) {
        size_t n = f.readBytesUntil('\n', line, sizeof(line) - 1);
        line[n] = '\0';
        if (strncmp(line, "offset=", 7) == 0) out_pos->offset = (uint32_t)strtoul(line + 7, nullptr, 10);
        else if (strncmp(line, "font=", 5) == 0) out_pos->font_family = atoi(line + 5);
        else if (strncmp(line, "size=", 5) == 0) out_pos->font_size_idx = atoi(line + 5);
        else if (strncmp(line, "dark=", 5) == 0) out_pos->dark_mode = (atoi(line + 5) != 0);
    }
    f.close();
    out_pos->valid = true;
    return true;
}

bool reader_save_pos(const char* slug, const BookPos& pos) {
    char path[96];
    snprintf(path, sizeof(path), "/books/%s/book.pos", slug);
    File f = SD.open(path, FILE_WRITE);
    if (!f) return false;
    f.printf("offset=%lu\nfont=%d\nsize=%d\ndark=%d\n",
             (unsigned long)pos.offset, pos.font_family, pos.font_size_idx, pos.dark_mode ? 1 : 0);
    f.close();
    return true;
}

static bool render_inline_image(const char* slug, const char* img_name) {
    char path[112];
    snprintf(path, sizeof(path), "/books/%s/%s", slug, img_name);
    File f = SD.open(path, FILE_READ);
    if (!f || f.size() != EPD_FB_BYTES) {
        if (f) f.close();
        return false;
    }
    size_t n = f.read(display_fb(), EPD_FB_BYTES);
    f.close();
    return n == EPD_FB_BYTES;
}

static void draw_status_bar(const char* title, uint32_t cur_offset, uint32_t total_size) {
    int y_line = EPD_H - STATUS_H;
    fb_draw_hline(MARGIN_X, y_line, EPD_W - 2 * MARGIN_X, true);

    char short_title[36];
    strncpy(short_title, title, sizeof(short_title) - 1);
    short_title[sizeof(short_title) - 1] = '\0';
    fb_draw_tiny_text(MARGIN_X, y_line + 5, short_title, 1, true);

    int pct = (total_size > 0) ? (int)((uint64_t)cur_offset * 100ULL / total_size) : 0;
    if (pct > 100) pct = 100;
    char pct_buf[16];
    snprintf(pct_buf, sizeof(pct_buf), "%d%%", pct);
    int pw = fb_tiny_text_width(pct_buf, 1);
    fb_draw_tiny_text(EPD_W - MARGIN_X - pw, y_line + 5, pct_buf, 1, true);
}

bool reader_render_page(
    const char* slug,
    const char* title,
    uint32_t start_offset,
    uint32_t* out_next_offset,
    uint32_t* out_file_size,
    bool* out_is_image_page
) {
    *out_is_image_page = false;
    char path[96];
    snprintf(path, sizeof(path), "/books/%s/book.bin", slug);
    File f = SD.open(path, FILE_READ);
    if (!f) return false;

    uint32_t fsize = (uint32_t)f.size();
    *out_file_size = fsize;
    if (start_offset >= fsize) start_offset = (fsize > 0) ? fsize - 1 : 0;

    // Read a 4KB window starting at start_offset (plenty for one 400x300 page)
    constexpr size_t WIN_SIZE = 4096;
    static char buf[WIN_SIZE + 1];
    f.seek(start_offset);
    size_t len = f.read((uint8_t*)buf, WIN_SIZE);
    f.close();
    buf[len] = '\0';

    size_t pos = 0;
    // Skip leading whitespace/newlines at top of page
    while (pos < len && (buf[pos] == ' ' || buf[pos] == '\n' || buf[pos] == '\r')) pos++;

    // Check if this page starts directly on an inline image marker <<IMG:img_001.bin>>
    if (pos + 7 < len && strncmp(buf + pos, "<<IMG:", 6) == 0) {
        char* end_tag = strstr(buf + pos + 6, ">>");
        if (end_tag && (end_tag - (buf + pos + 6)) < 32) {
            char img_name[32];
            size_t ilen = (size_t)(end_tag - (buf + pos + 6));
            memcpy(img_name, buf + pos + 6, ilen);
            img_name[ilen] = '\0';
            size_t after_tag = (size_t)((end_tag + 2) - buf);
            while (after_tag < len && (buf[after_tag] == '\n' || buf[after_tag] == '\r' || buf[after_tag] == ' ')) {
                after_tag++;
            }
            if (render_inline_image(slug, img_name)) {
                *out_is_image_page = true;
                *out_next_offset = start_offset + (uint32_t)after_tag;
                return true;
            }
            // If image file missing, skip tag and continue rendering text
            pos = after_tag;
        }
    }

    fb_clear(true);
    int lh = font_line_height();
    int space_w = font_measure_char(' ');
    int y = MARGIN_TOP;
    int x = MARGIN_X;
    bool page_full = false;

    while (pos < len && !page_full) {
        // Stop before an inline image marker if we already drew text on this page
        if (pos + 6 < len && strncmp(buf + pos, "<<IMG:", 6) == 0) {
            if (y > MARGIN_TOP || x > MARGIN_X) {
                break; // Next page will show the full-screen illustration
            }
        }

        if (buf[pos] == '\n') {
            // Paragraph break
            pos++;
            while (pos < len && buf[pos] == '\r') pos++;
            if (pos < len && buf[pos] == '\n') {
                pos++;
                y += lh + (lh / 3);
            } else {
                y += lh;
            }
            x = MARGIN_X;
            if (y + lh > TEXT_MAX_Y) {
                page_full = true;
            }
            continue;
        }

        if (buf[pos] == ' ' || buf[pos] == '\r' || buf[pos] == '\t') {
            pos++;
            continue;
        }

        // Extract next word
        size_t wstart = pos;
        while (pos < len && buf[pos] != ' ' && buf[pos] != '\n' && buf[pos] != '\r' && buf[pos] != '\t') {
            pos++;
        }
        size_t wlen = pos - wstart;
        int ww = font_measure_text(buf + wstart, wlen);

        // Wrap to next line if needed
        if (x > MARGIN_X && (x + space_w + ww) > (MARGIN_X + TEXT_MAX_W)) {
            y += lh;
            x = MARGIN_X;
            if (y + lh > TEXT_MAX_Y) {
                pos = wstart; // Rewind so next page starts cleanly on this word
                page_full = true;
                break;
            }
        }

        if (x > MARGIN_X) x += space_w;

        // If a single long word exceeds line width, clip safely
        if (ww > TEXT_MAX_W) {
            size_t fit = 1;
            while (fit < wlen && font_measure_text(buf + wstart, fit + 1) <= TEXT_MAX_W) fit++;
            font_draw_text(x, y, buf + wstart, fit, true);
            pos = wstart + fit;
            y += lh;
            x = MARGIN_X;
            if (y + lh > TEXT_MAX_Y) page_full = true;
        } else {
            font_draw_text(x, y, buf + wstart, wlen, true);
            x += ww;
        }
    }

    // Advance past trailing spaces/newlines so next_offset points to first visible word/tag
    while (pos < len && (buf[pos] == ' ' || buf[pos] == '\n' || buf[pos] == '\r')) pos++;

    uint32_t next_off = start_offset + (uint32_t)pos;
    if (next_off > fsize) next_off = fsize;
    *out_next_offset = next_off;

    draw_status_bar(title, start_offset, fsize);
    return true;
}

uint32_t reader_find_prev_offset(const char* slug, uint32_t current_offset) {
    if (current_offset == 0) return 0;
    // Heuristic backstep ~600 bytes aligned to word boundary
    uint32_t back = (current_offset > 600) ? (current_offset - 600) : 0;
    if (back == 0) return 0;

    char path[96];
    snprintf(path, sizeof(path), "/books/%s/book.bin", slug);
    File f = SD.open(path, FILE_READ);
    if (!f) return 0;
    f.seek(back);
    int c;
    while (back < current_offset && (c = f.read()) >= 0) {
        back++;
        if (c == ' ' || c == '\n') break;
    }
    f.close();
    return (back < current_offset) ? back : 0;
}
