#pragma once
#include <Arduino.h>

enum ButtonEvent : uint8_t {
    BTN_NONE = 0,
    BTN_PRV,
    BTN_NEXT,
    BTN_OK,
    BTN_HOME,
    BTN_EXIT
};

void power_init();
void power_epd_on();
void power_epd_off();
bool power_sd_mount();
void power_sd_unmount();

// Returns button pressed during wake from deep sleep (if any), else BTN_NONE.
ButtonEvent power_get_wake_button();

// Non-blocking debounced button poll.
ButtonEvent power_poll_button();

// Cuts SD & EPD power rails, isolates SPI pins, and enters ESP32-S3 deep sleep.
void power_enter_deep_sleep();
