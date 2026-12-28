#pragma once
#include <Arduino.h>

constexpr int MAX_BOOKS = 128;

struct BookEntry {
    char slug[48];
    char title[48];
};

struct BookPos {
    uint32_t offset;
    int      font_family;
    int      font_size_idx;
    bool     dark_mode;
    bool     valid;
};

int  reader_scan_books(BookEntry* out_list, int max_count);
bool reader_load_pos(const char* slug, BookPos* out_pos);
bool reader_save_pos(const char* slug, const BookPos& pos);

// Renders a page starting at `start_offset` into display_fb().
// Sets `next_offset` to the byte offset immediately after the last word/image on this page,
// and `file_size` to the total size of book.bin.
// Returns true if rendered successfully.
bool reader_render_page(
    const char* slug,
    const char* title,
    uint32_t start_offset,
    uint32_t* out_next_offset,
    uint32_t* out_file_size,
    bool* out_is_image_page
);

// Estimates a clean previous-page start offset when RTC history stack is empty.
uint32_t reader_find_prev_offset(const char* slug, uint32_t current_offset);
