#pragma once
#include <Arduino.h>

constexpr int MAX_PICS = 512;

struct PicEntry {
    char name[48];
};

int  pictures_scan(PicEntry* out_list, int max_count);
bool pictures_render(const char* name);
void pictures_render_empty();
