#pragma once
#include <Arduino.h>

constexpr int FONT_FAMILY_SANS  = 0;
constexpr int FONT_FAMILY_SERIF = 1;
constexpr int FONT_SIZE_COUNT   = 4;
constexpr int FONT_SIZES[FONT_SIZE_COUNT] = { 16, 20, 24, 28 };

bool font_load(int family, int size_idx);
bool font_is_loaded();
int  font_line_height();
int  font_measure_char(char c);
int  font_measure_text(const char* text, size_t len);
void font_draw_text(int x, int y, const char* text, size_t len, bool black = true);
void font_draw_cstr(int x, int y, const char* text, bool black = true);
