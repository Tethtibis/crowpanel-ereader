#include "mode_pictures.h"
#include "display_bus.h"
#include "font_engine.h"
#include "pins.h"
#include <SD.h>
#include <string.h>
#include <stdlib.h>

static int cmp_pics(const void* a, const void* b) {
    return strcasecmp(((const PicEntry*)a)->name, ((const PicEntry*)b)->name);
}

int pictures_scan(PicEntry* out_list, int max_count) {
    File root = SD.open("/screensavers");
    if (!root || !root.isDirectory()) return 0;

    int count = 0;
    File entry = root.openNextFile();
    while (entry && count < max_count) {
        if (!entry.isDirectory() && entry.size() == EPD_FB_BYTES) {
            const char* raw_name = entry.name();
            const char* fname = strrchr(raw_name, '/');
            fname = fname ? (fname + 1) : raw_name;
            size_t len = strlen(fname);
            if (fname[0] != '.' && len > 4 && strcasecmp(fname + len - 4, ".bin") == 0) {
                strncpy(out_list[count].name, fname, sizeof(out_list[count].name) - 1);
                out_list[count].name[sizeof(out_list[count].name) - 1] = '\0';
                count++;
            }
        }
        entry.close();
        entry = root.openNextFile();
    }
    root.close();

    if (count > 1) qsort(out_list, count, sizeof(PicEntry), cmp_pics);
    return count;
}

bool pictures_render(const char* name) {
    char path[96];
    snprintf(path, sizeof(path), "/screensavers/%s", name);
    File f = SD.open(path, FILE_READ);
    if (!f || f.size() != EPD_FB_BYTES) {
        if (f) f.close();
        return false;
    }
    size_t n = f.read(display_fb(), EPD_FB_BYTES);
    f.close();
    return n == EPD_FB_BYTES;
}

void pictures_render_empty() {
    fb_clear(true);
    fb_draw_rect(12, 12, EPD_W - 24, EPD_H - 24, true);
    font_draw_cstr(32, 42, "Picture Mode", true);
    fb_draw_hline(32, 74, EPD_W - 64, true);
    fb_draw_tiny_text(32, 98,  "No 400x300 .bin images found in /screensavers/.", 1, true);
    fb_draw_tiny_text(32, 120, "Run crowpack on your PC -> Picture Mode tab", 1, true);
    fb_draw_tiny_text(32, 136, "to batch-dither JPG/PNG/WEBP images to microSD.", 1, true);
    fb_draw_tiny_text(32, 240, "Press EXIT or MENU to return.", 1, true);
}
