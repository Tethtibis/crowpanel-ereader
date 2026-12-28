#include "font_engine.h"
#include "display_bus.h"
#include <SD.h>
#include <stdlib.h>
#include <string.h>

#pragma pack(push, 1)
struct BfntHeader {
    char     magic[4];
    uint8_t  version;
    uint8_t  px_size;
    uint8_t  line_height;
    uint8_t  ascent;
    uint16_t first_cp;
    uint16_t last_cp;
};

struct BfntGlyph {
    uint32_t offset;
    uint8_t  width;
    uint8_t  height;
    int8_t   x_offset;
    int8_t   y_offset;
    uint8_t  x_advance;
    uint8_t  pad[3];
};
#pragma pack(pop)

static uint8_t*  s_blob = nullptr;
static size_t    s_blob_size = 0;
static BfntHeader s_hdr = {};
static const BfntGlyph* s_glyphs = nullptr;
static const uint8_t*   s_bitmaps = nullptr;
static int s_cur_family = -1;
static int s_cur_size_idx = -1;

bool font_load(int family, int size_idx) {
    if (size_idx < 0 || size_idx >= FONT_SIZE_COUNT) size_idx = 1;
    family = (family == FONT_FAMILY_SERIF) ? FONT_FAMILY_SERIF : FONT_FAMILY_SANS;

    if (s_blob && s_cur_family == family && s_cur_size_idx == size_idx) {
        return true;
    }

    char path[48];
    snprintf(path, sizeof(path), "/fonts/%s_%d.bfnt",
             family == FONT_FAMILY_SERIF ? "serif" : "sans",
             FONT_SIZES[size_idx]);

    File f = SD.open(path, FILE_READ);
    if (!f) {
        return false;
    }
    size_t sz = f.size();
    if (sz < sizeof(BfntHeader) + sizeof(BfntGlyph) || sz > 256 * 1024) {
        f.close();
        return false;
    }

    uint8_t* buf = (uint8_t*)malloc(sz);
    if (!buf) {
        f.close();
        return false;
    }
    size_t n = f.read(buf, sz);
    f.close();
    if (n != sz) {
        free(buf);
        return false;
    }

    BfntHeader hdr;
    memcpy(&hdr, buf, sizeof(BfntHeader));
    if (memcmp(hdr.magic, "BFNT", 4) != 0 || hdr.version != 1 || hdr.last_cp < hdr.first_cp) {
        free(buf);
        return false;
    }
    size_t count = (size_t)(hdr.last_cp - hdr.first_cp + 1);
    size_t table_bytes = count * sizeof(BfntGlyph);
    if (sizeof(BfntHeader) + table_bytes > sz) {
        free(buf);
        return false;
    }

    if (s_blob) free(s_blob);
    s_blob = buf;
    s_blob_size = sz;
    s_hdr = hdr;
    s_glyphs = (const BfntGlyph*)(s_blob + sizeof(BfntHeader));
    s_bitmaps = s_blob + sizeof(BfntHeader) + table_bytes;
    s_cur_family = family;
    s_cur_size_idx = size_idx;
    return true;
}

bool font_is_loaded() {
    return s_blob != nullptr;
}

int font_line_height() {
    if (!s_blob) return 16;
    return (int)s_hdr.line_height + 2;
}

int font_measure_char(char c) {
    if (!s_blob) return 12;
    unsigned char uc = (unsigned char)c;
    if (uc < s_hdr.first_cp || uc > s_hdr.last_cp) uc = '?';
    return (int)s_glyphs[uc - s_hdr.first_cp].x_advance;
}

int font_measure_text(const char* text, size_t len) {
    if (!s_blob) return (int)len * 12;
    int w = 0;
    for (size_t i = 0; i < len; i++) {
        w += font_measure_char(text[i]);
    }
    return w;
}

void font_draw_text(int x, int y, const char* text, size_t len, bool black) {
    if (!s_blob) {
        char tmp[96];
        size_t n = min(len, sizeof(tmp) - 1);
        memcpy(tmp, text, n);
        tmp[n] = '\0';
        fb_draw_tiny_text(x, y, tmp, 2, black);
        return;
    }

    int cx = x;
    size_t bitmap_max = s_blob_size - (size_t)(s_bitmaps - s_blob);
    for (size_t i = 0; i < len; i++) {
        unsigned char uc = (unsigned char)text[i];
        if (uc < s_hdr.first_cp || uc > s_hdr.last_cp) uc = '?';
        const BfntGlyph& g = s_glyphs[uc - s_hdr.first_cp];
        if (g.width > 0 && g.height > 0) {
            int row_bytes = (g.width + 7) >> 3;
            size_t needed = (size_t)g.offset + (size_t)row_bytes * g.height;
            if (needed <= bitmap_max) {
                const uint8_t* src = s_bitmaps + g.offset;
                int gx = cx + g.x_offset;
                int gy = y + g.y_offset;
                for (int r = 0; r < g.height; r++) {
                    const uint8_t* row_ptr = src + r * row_bytes;
                    for (int col = 0; col < g.width; col++) {
                        if (row_ptr[col >> 3] & (0x80 >> (col & 7))) {
                            fb_set_pixel(gx + col, gy + r, black);
                        }
                    }
                }
            }
        }
        cx += g.x_advance;
    }
}

void font_draw_cstr(int x, int y, const char* text, bool black) {
    font_draw_text(x, y, text, strlen(text), black);
}
