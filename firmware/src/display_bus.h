#pragma once
#include <Arduino.h>
#include "pins.h"

enum RefreshMode : uint8_t {
    REFRESH_FULL = 0,
    REFRESH_FAST,
    REFRESH_PARTIAL
};

void display_init_gpio();
void display_sleep();
void display_flush(RefreshMode mode, bool dark_mode);

// Framebuffer manipulation (1 = White background, 0 = Black ink)
uint8_t* display_fb();
void fb_clear(bool white = true);
void fb_set_pixel(int x, int y, bool black);
void fb_fill_rect(int x, int y, int w, int h, bool black);
void fb_draw_rect(int x, int y, int w, int h, bool black);
void fb_draw_hline(int x, int y, int w, bool black);
void fb_blit_raw_15k(const uint8_t* raw_15k);

// Built-in 5x7 fallback font (for status bar & empty-state/error screens)
void fb_draw_tiny_text(int x, int y, const char* text, int scale = 1, bool black = true);
int  fb_tiny_text_width(const char* text, int scale = 1);
